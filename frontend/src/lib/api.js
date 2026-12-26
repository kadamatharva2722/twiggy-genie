// Same-origin API client. Session auth relies strictly on HttpOnly cookies —
// no session or MCP tokens are ever stored in localStorage or sessionStorage.

export class ApiError extends Error {
  constructor(message, { code = 'UNKNOWN', status = 0, details = {} } = {}) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export function parseErrorPayload(data, fallbackStatus = 0) {
  if (data && typeof data === 'object' && data.error) {
    return new ApiError(data.error.message || 'Request failed.', {
      code: data.error.code || 'INTERNAL_ERROR',
      status: fallbackStatus,
      details: data.error.details || {},
    });
  }
  if (data && typeof data.detail === 'string') {
    return new ApiError(data.detail, {
      code: fallbackStatus === 404 ? 'NOT_FOUND' : 'INTERNAL_ERROR',
      status: fallbackStatus,
    });
  }
  return new ApiError('Something went wrong. Please try again.', {
    code: fallbackStatus === 429 ? 'RATE_LIMITED' : 'INTERNAL_ERROR',
    status: fallbackStatus,
  });
}

async function request(path, { method = 'GET', body, signal } = {}) {
  const headers = {};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  const resp = await fetch(path, {
    method,
    headers,
    credentials: 'same-origin',
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });
  let data = null;
  const contentType = resp.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
  }
  if (!resp.ok) {
    throw parseErrorPayload(data, resp.status);
  }
  return data;
}

export const api = {
  // Auth
  me: () => request('/api/auth/me'),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: payload }),
  signup: (payload) => request('/api/auth/signup', { method: 'POST', body: payload }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),

  // MCP tokens
  listTokens: () => request('/api/auth/tokens'),
  createToken: (label) => request('/api/auth/tokens', { method: 'POST', body: { label } }),
  revokeToken: (tokenId) => request(`/api/auth/tokens/${encodeURIComponent(tokenId)}`, { method: 'DELETE' }),

  // Profile
  getProfile: () => request('/api/profile'),
  updateProfile: (payload) => request('/api/profile', { method: 'PATCH', body: payload }),

  // Cart
  getCart: () => request('/api/cart'),
  updateCartItem: (dishId, quantity) =>
    request(`/api/cart/items/${encodeURIComponent(dishId)}`, {
      method: 'PATCH',
      body: { quantity },
    }),
  removeCartItem: (dishId) =>
    request(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'DELETE' }),
  clearCart: () => request('/api/cart', { method: 'DELETE' }),
  previewCart: () => request('/api/cart/preview', { method: 'POST', body: {} }),

  // Orders
  listOrders: () => request('/api/orders'),
  cancelOrder: (orderId) =>
    request(`/api/orders/${encodeURIComponent(orderId)}/cancel`, { method: 'POST', body: {} }),

  // Conversations
  listConversations: () => request('/api/conversations'),
  getConversation: (conversationId) =>
    request(`/api/conversations/${encodeURIComponent(conversationId)}`),
  deleteConversation: (conversationId) =>
    request(`/api/conversations/${encodeURIComponent(conversationId)}`, { method: 'DELETE' }),
  removeQueuedRestaurant: (conversationId, restaurantId) =>
    request(
      `/api/conversations/${encodeURIComponent(conversationId)}/queue/${encodeURIComponent(restaurantId)}`,
      { method: 'DELETE' },
    ),
};
