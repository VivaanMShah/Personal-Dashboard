// Chats are saved as files on the PC (data/chats/, via /api/chats); this browser keeps a copy in localStorage.
export const KEY = "dash-chats";
export const newChat = () => ({ id: Date.now().toString(36), title: "New chat", messages: [], ctx: 0, at: Date.now() });
export const localChats = () => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } };
export const clean = (c) => ({ ...c, messages: c.messages.map(({ live, ...m }) => m) });
// server files + this browser's copy, by id; whichever was changed last wins
export const merge = (server, local) => {
  const by = new Map(server.map((c) => [c.id, c]));
  for (const c of local) if (!by.has(c.id) || (c.at || 0) > (by.get(c.id).at || 0)) by.set(c.id, c);
  return [...by.values()].sort((a, b) => (b.at || 0) - (a.at || 0));
};
