import { normalizeWs as normalizedText } from './parts'
import type { ChatMessage, ChatMessagePart } from './types'

function sameOccurrencePart(stored: ChatMessagePart, local: ChatMessagePart): boolean {
  if (stored.type === 'tool-call' && local.type === 'tool-call') {
    return Boolean(stored.toolCallId) && stored.toolCallId === local.toolCallId
  }

  return stored.type === 'text' && local.type === 'text' && normalizedText(stored.text) === normalizedText(local.text)
}

/** Subtract an ordered, tool-anchored prefix within an already matched user
 * interval. Hydration can fold several live bubbles into one durable row;
 * bubble ordinals and equal text alone cannot establish that coverage. */
export function withoutCoveredAssistantPrefix(stored: ChatMessage[], local: ChatMessage[]): ChatMessage[] {
  // Narration is not an occurrence, on either side. A window that attached
  // mid-turn holds the answer text but never saw the `reasoning.delta` frames,
  // and a live row can lead with reasoning the durable row never received
  // (`appendReasoningDelta`'s replace branch attaches it before any text).
  // Either asymmetry would stall the walk before the shared tool anchor and
  // leave the live bubble of an already-covered answer on screen.
  const parts = stored
    .flatMap(message => (message.role === 'assistant' ? message.parts : []))
    .filter(part => part.type !== 'reasoning')

  let cursor = 0
  let anchored = false
  let stopped = false
  const remaining: ChatMessage[] = []

  for (const message of local) {
    if (stopped || message.role !== 'assistant' || message.error) {
      stopped = true
      remaining.push(message)

      continue
    }

    const walkable = message.parts.filter(part => part.type !== 'reasoning')

    // A row that is nothing but narration has no occurrence to prove coverage
    // with — it is never folded.
    if (!walkable.length) {
      stopped = true
      remaining.push(message)

      continue
    }

    let consumed = 0
    let sliceFrom = 0

    for (let index = 0; index < message.parts.length; index += 1) {
      const part = message.parts[index]

      if (part.type === 'reasoning') {
        continue
      }

      // The durable fold also carries tool occurrences the live window never
      // rendered — a turn that streamed while the pane was away can lose the
      // second tool of a parallel pair to the frame watermarks, while the
      // stored rows keep it. Stored TOOL parts between matched occurrences
      // are coverage, not identity: skip them. Stored TEXT is not skippable —
      // that would let a later equal paragraph stand in for prose the run
      // never streamed — and the anchor rule below still demands at least one
      // matched tool before anything folds.
      for (;;) {
        const stored = parts[cursor]

        if (!stored || stored.type !== 'tool-call') {
          break
        }

        if (part.type === 'tool-call' && stored.toolCallId === part.toolCallId) {
          break
        }

        cursor += 1
      }

      if (!parts[cursor] || !sameOccurrencePart(parts[cursor], part)) {
        break
      }

      anchored ||= part.type === 'tool-call'
      cursor += 1
      consumed += 1
      sliceFrom = index + 1
    }

    if (consumed < walkable.length) {
      stopped = true
      remaining.push(consumed ? { ...message, parts: message.parts.slice(sliceFrom) } : message)
    } else if (sliceFrom < message.parts.length) {
      // Narration after the last covered occurrence can belong to the next
      // segment. No durable occurrence proves this trailing part was seen.
      stopped = true
      remaining.push({ ...message, parts: message.parts.slice(sliceFrom) })
    }
  }

  // A coincidentally equal paragraph, without the same tool occurrence after
  // it, is insufficient evidence to remove anything.
  return anchored ? remaining : local
}

export function sameToolCall(stored: ChatMessagePart, local: ChatMessagePart): boolean {
  return (
    stored.type === 'tool-call' &&
    local.type === 'tool-call' &&
    Boolean(stored.toolCallId) &&
    stored.toolCallId === local.toolCallId &&
    (!stored.toolName || !local.toolName || stored.toolName === local.toolName)
  )
}

// The journal keeps tool identities and order but omits payloads. Within
// each tool interval consume reasoning once, ignoring intervening prose.
export function mergeProgress(saved: ChatMessage, live: ChatMessage): ChatMessage {
  const parts = [...saved.parts]
  let cursor = 0
  for (const part of live.parts) {
    if (part.type === 'tool-call') {
      const index = part.toolCallId
        ? parts.findIndex(p => sameToolCall(p, part))
        : parts.findIndex((p, i) => i >= cursor && p.type === 'tool-call' && !p.toolCallId && p.toolName === part.toolName)
      const stub = parts[index]
      if (stub?.type === 'tool-call') {
        const completed = stub.result !== undefined && part.result === undefined ? stub : part
        parts[index] = { ...stub, ...part, ...completed, args: Object.keys(part.args ?? {}).length ? part.args : stub.args }
        cursor = index + 1
      } else {
        cursor = parts.push(part)
      }
    } else if (part.type === 'reasoning') {
      cursor = mergeReasoning(parts, cursor, part)
    }
  }
  return { ...saved, parts }
}

function mergeReasoning(parts: ChatMessagePart[], cursor: number, part: Extract<ChatMessagePart, { type: 'reasoning' }>) {
  const incoming = normalizedText(part.text)
  let insert = cursor
  for (let i = cursor; i < parts.length && parts[i].type !== 'tool-call'; i++) {
    const existing = parts[i]
    if (existing.type !== 'reasoning') {
      continue
    }
    insert = i + 1
    const current = normalizedText(existing.text)
    if (existing.parentId === part.parentId && (current.startsWith(incoming) || incoming.startsWith(current))) {
      parts[i] = current.length >= incoming.length ? existing : part
      return insert
    }
  }
  parts.splice(insert, 0, part)
  return insert + 1
}

function storedTailCoversPart(storedTail: ChatMessagePart[], part: ChatMessagePart): boolean {
  if (part.type === 'text') {
    const text = normalizedText(part.text)

    return Boolean(text) && storedTail.some(candidate => candidate.type === 'text' && normalizedText(candidate.text).startsWith(text))
  }

  if (part.type === 'reasoning') {
    const text = normalizedText(part.text)

    return Boolean(text) && storedTail.some(candidate => candidate.type === 'reasoning' && normalizedText(candidate.text) === text)
  }

  return false
}

function trimLeadingCoveredNonToolParts(messages: ChatMessage[], storedTail: ChatMessagePart[]): ChatMessage[] {
  const remaining: ChatMessage[] = []
  let stopped = false

  for (const message of messages) {
    if (stopped || message.role !== 'assistant' || message.error) {
      stopped = true
      remaining.push(message)

      continue
    }

    let consumed = 0

    for (const part of message.parts) {
      if (!storedTailCoversPart(storedTail, part)) {
        break
      }

      consumed += 1
    }

    if (consumed < message.parts.length) {
      stopped = true
      remaining.push(consumed ? { ...message, parts: message.parts.slice(consumed) } : message)
    }
  }

  return remaining
}

export function withoutPageTruncatedCoveredPrefix(stored: ChatMessage[], local: ChatMessage[]): ChatMessage[] | null {
  const storedParts = stored.flatMap(message => (message.role === 'assistant' ? message.parts : []))
  const storedTools = new Map<string, { index: number; part: ChatMessagePart }>()

  storedParts.forEach((part, index) => {
    if (part.type === 'tool-call' && part.toolCallId) {
      storedTools.set(part.toolCallId, { index, part })
    }
  })

  if (storedTools.size === 0) {
    return null
  }

  let match: { messageIndex: number; partIndex: number; storedIndex: number } | null = null

  local.forEach((message, messageIndex) => {
    if (message.role !== 'assistant' || message.error) {
      return
    }

    message.parts.forEach((part, partIndex) => {
      if (part.type !== 'tool-call' || !part.toolCallId) {
        return
      }

      const candidate = storedTools.get(part.toolCallId)

      if (candidate && sameToolCall(candidate.part, part)) {
        match = { messageIndex, partIndex, storedIndex: candidate.index }
      }
    })
  })

  if (!match) {
    return null
  }

  const { messageIndex, partIndex, storedIndex } = match as {
    messageIndex: number
    partIndex: number
    storedIndex: number
  }
  const matchedMessage = local[messageIndex]
  const trailingParts = matchedMessage.parts.slice(partIndex + 1)
  const remainder = [
    ...(trailingParts.length ? [{ ...matchedMessage, parts: trailingParts }] : []),
    ...local.slice(messageIndex + 1)
  ]

  return trimLeadingCoveredNonToolParts(remainder, storedParts.slice(storedIndex + 1))
}
