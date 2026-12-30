# İTÜ Plugin Security & Usage Rules

- **Never ask the user to type their ITU password in chat.** If `itu_auth_status` shows credentials are missing or authentication fails, instruct the user to run `itu-mcp login` in their local terminal so credentials are saved securely in macOS Keychain / system keyring.
- **Always confirm before sending email.** `mail_send` is only available if the user turned it on with `--enable-mail-send`; never turn it on for them. When the user asks to send an email via `mail_send`, first call `mail_send` without `confirm: true` (or show the exact recipient list, CC, subject, body, and attachments in chat) and wait for explicit user approval before calling `mail_send` with `confirm: true`.
- **OBS is strictly read-only.** Never attempt to register, add, drop, or modify courses or personal records on OBS/Kepler.
- **Never bypass CAPTCHA or 2FA.** If ITU `girisv3` presents a CAPTCHA or two-factor authentication prompt, report it clearly and guide the user to sign in via their browser and import their session cookies with `itu-mcp import-cookies`.
- **Read downloaded files directly.** After `ninova_download_file` or `mail_download_attachment` returns a local `path`, open and read it with `read_file` when the user wants summaries, explanations, or assignment breakdowns.
