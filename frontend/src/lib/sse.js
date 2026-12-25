import { parseErrorPayload } from './api';

/**
 * Stream SSE events from POST /api/chat using fetch + ReadableStream.
 * Calls onEvent(eventName, payload) for each parsed frame.
 */
export async function streamChat({ message, conversationId, signal, onEvent }) {
  const body = { message };
  if (conversationId) {
    body.conversation_id = conversationId;
  }

  const resp = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify(body),
    signal,
  });

  if (!resp.ok) {
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    throw parseErrorPayload(data, resp.status);
  }

  if (!resp.body) {
    throw new Error('Streaming response is not available in this browser.');
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const processBlock = (block) => {
    const lines = block.split('\n');
    let eventName = '';
    const dataLines = [];
    for (const rawLine of lines) {
      const line = rawLine.trimEnd();
      if (!line || line.startsWith(':')) continue;
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!eventName) return;
    let payload = {};
    if (dataLines.length > 0) {
      const raw = dataLines.join('\n');
      try {
        payload = JSON.parse(raw);
      } catch {
        payload = { raw };
      }
    }
    onEvent(eventName, payload);
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');

    let sepIndex = buffer.indexOf('\n\n');
    while (sepIndex !== -1) {
      const block = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + 2);
      if (block.trim()) {
        processBlock(block);
      }
      sepIndex = buffer.indexOf('\n\n');
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    processBlock(buffer);
  }
}
