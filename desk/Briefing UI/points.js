// What Winston brings up. The appointment and the follow-up come from ../Today UI/sample-days.js.
// The draft is the one Winston's own demonstration job writes (Winston/winston/jobs/azores.py). Everything is invented.
//
// A point with `yes` asks something and waits. One without moves on when Winston has finished speaking.
const BriefingPoints = (() => {
  const NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
  const number = n => NUMBERS[n] || String(n);
  /** "11:30" as a person says it: "half past eleven". */
  function clock(at) {
    const [hour, minute] = at.split(":").map(Number), h = number(hour % 12 || 12);
    return minute === 0 ? h : minute === 30 ? `half past ${h}` : minute === 15 ? `quarter past ${h}` : at;
  }

  function from(day) {
    const items = [...day.brief.first, ...day.brief.more], find = text => items.find(i => i.text.startsWith(text));
    const visit = day.events.find(e => e.day === 0), call = day.events.find(e => e.day === 0 && e.text.includes("insurer"));
    const quote = find("Approve the plumber's quote"), claim = find("Geyser claim");
    const days = Math.round((Date.parse(day.brief.date) - Date.parse(claim.asked_at.slice(0, 10))) / 864e5);
    const place = visit.where.toLowerCase();

    const points = [
      { id: "draft", headline: "The Azores draft is ready", support: "The 2022 and 2023 statements are attached.",
        say: { text: ["Morning, sir.", "The Azores draft is ready.", "Both years' statements are attached.", "Would you like to look it over?"], pace: .95 },
        yes: "Review draft",
        draft: { title: "The Azores draft", to: "Jane Sample <jane.sample@example.com>", subject: "Unit 3 Azores - financial statements 2022 and 2023",
          body: ["Dear Jane,", "Please find attached the final financial statements for Unit 3, Azores, for 2022 and 2023, combined into a single PDF in year order.", "Kind regards,\nCraige"],
          attachment: "Unit 3 Azores - Financial Statements 2022-2023.pdf" } },
      { id: "visit", headline: `Site visit at ${visit.at}`, support: `With the plumber, at ${place}.`,
        say: { text: [`You're meeting the plumber at ${place} at ${clock(visit.at)}.`,
          ...(quote?.due_at === day.brief.date ? ["The quote for that job needs your approval today."] : [])], pace: 1.05 } },
      { id: "claim", headline: "Chase the geyser claim", support: `${claim.asked_by} asked ${number(days)} days ago.`,
        say: { text: ["One follow-up, sir.", `The insurer hasn't come back on ${claim.asked_by.toLowerCase()}'s claim, and you're speaking to them at ${clock(call.at)}.`,
          "Shall I have it ready for the call?"], pace: 1 },
        yes: "Have it ready", no: "Leave it for now" },
    ];

    /** One sentence about what he actually did. Seeing a draft is never described as approving it. */
    function closing({ draft, claim: answer }) {
      const ready = `have the geyser claim ready for your call at ${clock(call.at)}`;
      if (draft === "viewed") return `You've seen the Azores draft, which is still unsent, and I'll ${answer === "accepted" ? ready : "leave the geyser claim for later"}.`;
      return answer === "accepted" ? `I'll keep the Azores draft until you want it, and ${ready}.`
        : `I'll keep the Azores draft and the geyser claim for later, so the plumber at ${clock(visit.at)} is next.`;
    }
    return { points, closing };
  }
  return { from, clock };
})();
if (typeof module !== "undefined") module.exports = BriefingPoints;
