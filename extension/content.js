chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !["scan", "fill", "check", "next", "prepareSubmit", "submit"].includes(msg.cmd)) return;
  Promise.resolve()
    .then(() => globalThis.FormAgent[msg.cmd](...(msg.args || [])))
    .then((result) => reply({ result }), (error) => reply({ error: error.message }));
  return true; // reply is async
});
