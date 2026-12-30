---
name: itu
description: >-
  Access Istanbul Technical University (İTÜ) Ninova, OBS/Kepler (read-only), and
  İTÜMail via the `itu-campus` MCP server. Use when the user asks about ITU
  courses, Ninova announcements, assignments, lecture slides/files, OBS class
  schedule, grades, transcript, or @itu.edu.tr emails.
---

# İTÜ Campus Skill (Ninova · OBS · İTÜMail)

Use the `itu-campus` MCP tools to work seamlessly across ITU Ninova, OBS/Kepler, and İTÜMail.

## First-Time Setup Check

If any tool reports missing credentials, call `itu_auth_status` and instruct the user to run in their terminal (never paste passwords in chat):

```bash
itu-mcp login
```

If ITU `girisv3` requests CAPTCHA or 2FA, guide them to import their browser session cookie:

```bash
itu-mcp import-cookies --domain ninova.itu.edu.tr
```

## Core Workflows

### 1. Ninova — Courses, Announcements, Assignments & Reading Files

1. Call `ninova_list_courses` to discover active semester courses and their URLs.
2. Call `ninova_get_announcements` (omit `course_url` for global Kampus1 notices, or pass a course URL for a specific class).
3. Call `ninova_list_assignments` to list upcoming homework; call `ninova_get_assignment_detail` to read instructions and see attached files.
4. Call `ninova_list_files` with `section: "class"` (`SinifDosyalari`) or `section: "course"` (`DersDosyalari`). If an entry has `kind: "folder"`, call `ninova_list_files` again with `folder_url` to browse inside it.
5. Call `ninova_download_file` with `file_url` and `course_name` to save PDFs, PPTX, DOCX, or ZIPs to `~/Documents/ITU/Ninova/<course_name>/`.
6. **Immediately inspect downloaded files** with `read_file` using the returned `path` so you can summarize slides, solve study questions, or extract homework requirements.

### 2. OBS / Kepler — Read-Only Academic Info

- `obs_get_profile`: Student info, department, advisor, GANO/GPA.
- `obs_get_courses`: Current semester registered courses & CRNs.
- `obs_get_schedule`: Weekly schedule (days, hours, buildings, rooms).
- `obs_get_grades`: Current term grades & exam scores.
- `obs_get_transcript`: Full transcript & GPA history.
- `obs_search_course_schedule`: Look up public ITU course schedules by department code (e.g. `BLG`, `MAT`, `FIZ`) — works even without login.

### 3. İTÜMail — Reading, Searching, Attachments & Confirmed Sending

- `mail_list_messages(unread_only=True)` or `mail_search(sender=..., subject=..., query=...)` to find emails from professors, assistants, or BİDB/Öğrenci İşleri.
- `mail_read_message(uid=...)` reads the full message without marking it as read.
- `mail_download_attachment(uid=..., filename=...)` saves attachments locally under `~/Documents/ITU/Mail/` so you can read them with `read_file`.
- `mail_send` (only available if the user enabled it): **Always** preview the email first (`confirm: false` or display in chat) and only send with `confirm: true` after the user explicitly says yes.

### 4. Combined Academic Briefing

When the user asks for a daily/weekly ITU briefing ("bu hafta ne var?", "durum özeti çıkar"), run in parallel:
- `ninova_get_announcements`
- `obs_get_schedule`
- `mail_list_messages(unread_only=True, limit=10)`
Then synthesize upcoming deadlines, unread professor emails, and today's classes into one clean summary.
