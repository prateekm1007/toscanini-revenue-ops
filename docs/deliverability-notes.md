# Deliverability Notes

Lightweight operating notes for Gmail-compatible cold outreach. This file is documentation only. It does not authorize sends, change application code, or store recipient lists, message bodies, contact records, credentials, or other personal data.

These notes align with the current fail-closed controls:

- DNS MX pre-check before a lead is drafted or sent.
- Draft-only `reply_monitor` inspection for replies, opt-outs, and bounce notices, with suppression of follow-ups.
- Owner-approval send gate in `revenue_ops/send_gate.py`. Default mode stays draft-only. The gate never auto-sends.

If legal basis, permission, list quality, or suppression status is uncertain, fail closed and do not send.

This is operating guidance, not legal advice.

## Six practical tactics

### 1. Strict list hygiene before drafting

Qualify the destination before any draft is written.

- Run a DNS MX pre-check on the recipient domain. Reject malformed addresses, NXDOMAIN, missing MX records, null MX, and DNS lookup errors.
- Use public B2B role addresses only (for example a published office, info, or practice inbox). Do not use purchased lists, scraped personal inboxes, or guessed personal addresses.
- Permanently suppress hard bounces with SMTP `5.1.1`, `5.1.2`, or `5.7.1`. Do not retry those destinations and do not send the scheduled follow-up unless a working public address is independently verified.
- Keep the bounce rate under 2%. Pause further sending if bounces cluster.
- Recheck suppression immediately before every approved send.

Gmail often files bounce notices in Spam as separate threads. Inspect Spam as well as the original sent thread. Feed those notices into `reply_monitor` so bounced leads are suppressed rather than treated as interested replies.

### 2. Plain-text, single-link, pixel-free copy

Keep each message short, human, and easy to classify as legitimate mail.

- Plain text only. Stay under 110 words.
- Include one clean HTTPS preview link. Confirm the preview host returns HTTP 200 with no redirect and no sign-in gate.
- No attachments.
- No hidden open-tracking pixels.
- No URL shorteners.
- No spam-trigger wording: avoid all-caps shouting, stacked punctuation, fake urgency, guaranteed-result claims, and deceptive subject lines.
- Identify the sender accurately. Do not fabricate a prior relationship.

### 3. Human-paced sending cadence and conservative daily caps

Personal Gmail is a low-volume channel. Treat volume and spacing as deliverability controls.

- Cap vetted sends at about 15–25 per day on personal Gmail.
- Space messages through the day. Do not burst-send a batch.
- Send only after explicit owner approval through the fail-closed send gate.
- Keep the auto-pipeline paused. Follow-ups stay unsent until a separate explicit approval after a fresh reply, opt-out, and bounce check.
- Do not raise the daily cap to “make up” a missed day.

### 4. Reply-first engagement and frictionless opt-out hygiene

Inbox providers weight genuine replies and complaints heavily. Make it easy for a recipient to say no.

- Write in a human tone. Ask for a reply rather than a click, download, or form fill.
- Include a plain opt-out line such as `Reply 'remove'...` in every message.
- Honor opt-out language immediately. `reply_monitor` classifies phrases such as `remove`, `unsubscribe`, and `do not contact`, and can suppress the lead so follow-ups stop.
- Suppress on any inbound reply as well as on opt-out. A replied lead is no longer a follow-up candidate.
- Run the monitor in dry-run first (`apply_suppression=False`), then apply suppression only from classified inbound replies, opt-outs, or bounce notices.
- Fast suppression prevents spam complaints. Do not send another message after a reply, opt-out, complaint, or hard bounce.

### 5. Custom secondary domain, SPF, DKIM, and DMARC

This is future setup for scale, not a current sending change.

When volume needs to rise above about 25 vetted emails per day:

- Move outreach off personal Gmail onto a custom secondary domain used only for this mail.
- Publish SPF for the sending service.
- Enable 2048-bit DKIM.
- Publish DMARC and keep SPF/DKIM aligned with the visible From domain.
- Ramp gradually over 2–3 weeks. Start well below the eventual cap and increase only while bounce and complaint rates stay low.
- Keep the same list-hygiene, copy, opt-out, and fail-closed send-gate rules during the ramp.

Do not buy a domain, change DNS, or start a ramp from this note alone. Those steps need a separate owner decision.

### 6. Clean preview-host HTTPS reputation and jurisdiction-aware compliance

The preview link and the legal footer are part of deliverability.

- Serve previews only over HTTPS on a stable public host. Avoid redirect chains, expired certificates, mixed content, and login walls.
- Keep preview pages free of covert tracking pixels.
- CAN-SPAM and CASL: include a valid physical postal address and a working opt-out in every commercial message. Honor opt-outs promptly.
- UK/EU GDPR and ePrivacy: use public B2B role emails only, include a clear opt-out, and do not use covert open-tracking pixels.
- Record jurisdiction with the lead. If the applicable rule is unclear, fail closed.

Do not commit the postal address, recipient addresses, or message bodies to this public repository. Keep those values in the operating mailbox and the live pipeline, outside Git.

## Conflicting tactics (explicitly prohibited)

The following tactics conflict with zero-auto-send, Gmail Terms of Service, list-hygiene rules, or UK/EU tracking rules. Do not use them.

- Automated inbox warm-up networks or bots. They send mail without the owner-approval gate and violate Gmail Terms of Service.
- Purchased lists or scraped personal contact lists.
- Hidden EU/UK open-tracking pixels without consent.
- Omitting opt-out instructions from any commercial message.
- URL shorteners, attachments, or deceptive From/subject lines used to evade filters.
- Retrying a hard-bounced address, or sending a follow-up after a reply, opt-out, complaint, or bounce.

## Immediate vs. future setup

| Control | Immediate (existing tools) | Future (scale beyond ~25/day) |
| --- | --- | --- |
| DNS MX pre-check before draft and send | Yes. Fail closed on dead or non-mail domains. | Keep the same pre-check. |
| Public B2B role emails only | Yes. No purchased or scraped personal lists. | Same rule on the new sending domain. |
| Hard-bounce suppression (`5.1.1` / `5.1.2` / `5.7.1`) | Yes. Inspect Spam as well as the sent thread; suppress via `reply_monitor`. | Same permanent suppression list. |
| Bounce rate under 2% | Yes. Pause if bounces cluster. | Same threshold during and after the ramp. |
| Plain-text, single HTTPS link, pixel-free, under 110 words | Yes. | Same copy rules. |
| Personal Gmail, ~15–25 vetted emails/day, spaced sends | Yes. Owner-approval send gate only. | Move off personal Gmail. |
| `Reply 'remove'...` opt-out and reply/opt-out suppression | Yes. Dry-run `reply_monitor`, then apply suppression. | Same monitor and suppression rules. |
| Fail-closed send gate | Yes. No auto-send. | Same gate on any future provider send. |
| Preview-host HTTPS reputation | Yes. HTTP 200, no redirects, no sign-in gate. | Same host hygiene. |
| CAN-SPAM / CASL address + opt-out; UK/EU public B2B role email + opt-out + no covert pixels | Yes. Keep addresses and bodies out of Git. | Same jurisdiction checks. |
| Custom secondary domain | Not in current setup. | Required before raising volume. |
| SPF, 2048-bit DKIM, DMARC alignment | Not required for the current personal-Gmail cap. | Required, with alignment to the From domain. |
| Gradual 2–3 week volume ramp | Not applicable at the current cap. | Required after domain authentication is in place. |
| Automated warm-up networks or bots | Prohibited. | Still prohibited. |

## Operating reminder

This note does not send mail, unpause routines, or approve follow-ups. Any future send still requires explicit owner approval, a fresh suppression check, and the fail-closed send gate.
