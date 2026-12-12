const MAX_BYTES = 10 * 1024 * 1024;

function isSaveAddress(address, domain) {
  const lower = address.toLowerCase();
  return lower.startsWith("save-") && lower.endsWith(`@${domain.toLowerCase()}`);
}

export default {
  async email(message, env) {
    if (message.rawSize > MAX_BYTES) return;
    if (!isSaveAddress(message.to, env.EMAIL_DOMAIN)) return;
    try {
      const response = await fetch(`${env.BOT_URL}/hooks/email`, {
        method: "POST",
        headers: {
          "Content-Type": "message/rfc822",
          "X-Worker-Secret": env.WORKER_SECRET,
          "X-Envelope-To": message.to,
          "X-Envelope-From": message.from,
        },
        body: await new Response(message.raw).arrayBuffer(),
      });
      if (!response.ok) console.log(`bot answered ${response.status}`);
    } catch (error) {
      console.log(`posting to the bot failed: ${error}`);
    }
  },
};
