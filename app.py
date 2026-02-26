#!/usr/bin/env python3
"""Outreach assistant.

Workflow:
1. Read contacts + user/company profile from SQLite.
2. Pick contacts not reached in a configurable number of days.
3. Draft behavioral-science-based personalized outreach emails.
4. Send draft bundle to the account owner for final review.
5. Mark contacts as queued-for-review in the database.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import smtplib
import sqlite3
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Iterable


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS account_profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  full_name TEXT NOT NULL,
  role TEXT NOT NULL,
  company_name TEXT NOT NULL,
  company_summary TEXT NOT NULL,
  value_proposition TEXT NOT NULL,
  owner_review_email TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  job_title TEXT NOT NULL,
  company TEXT NOT NULL,
  company_context TEXT NOT NULL,
  interests TEXT NOT NULL,
  last_contacted_at TEXT,
  outreach_status TEXT NOT NULL DEFAULT 'new',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach_drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  contact_id INTEGER NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  drafted_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending_owner_review',
  FOREIGN KEY(contact_id) REFERENCES contacts(id)
);
"""


@dataclass
class AccountProfile:
  full_name: str
  role: str
  company_name: str
  company_summary: str
  value_proposition: str
  owner_review_email: str


@dataclass
class Contact:
  id: int
  first_name: str
  last_name: str
  email: str
  job_title: str
  company: str
  company_context: str
  interests: str
  last_contacted_at: str | None


def utc_now_iso() -> str:
  return dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0).isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
  conn = sqlite3.connect(db_path)
  conn.row_factory = sqlite3.Row
  return conn


def init_db(conn: sqlite3.Connection) -> None:
  conn.executescript(SCHEMA_SQL)
  conn.commit()


def upsert_account_profile(conn: sqlite3.Connection, profile: AccountProfile) -> None:
  now = utc_now_iso()
  conn.execute(
      """
      INSERT INTO account_profile (
        id, full_name, role, company_name, company_summary,
        value_proposition, owner_review_email, created_at, updated_at
      ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(id) DO UPDATE SET
        full_name = excluded.full_name,
        role = excluded.role,
        company_name = excluded.company_name,
        company_summary = excluded.company_summary,
        value_proposition = excluded.value_proposition,
        owner_review_email = excluded.owner_review_email,
        updated_at = excluded.updated_at
      """,
      (
          profile.full_name,
          profile.role,
          profile.company_name,
          profile.company_summary,
          profile.value_proposition,
          profile.owner_review_email,
          now,
          now,
      ),
  )
  conn.commit()


def add_contact(conn: sqlite3.Connection, payload: dict[str, str]) -> None:
  now = utc_now_iso()
  conn.execute(
      """
      INSERT INTO contacts (
        first_name, last_name, email, job_title, company, company_context,
        interests, last_contacted_at, outreach_status, created_at, updated_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, 'new'), ?, ?)
      ON CONFLICT(email) DO UPDATE SET
        first_name = excluded.first_name,
        last_name = excluded.last_name,
        job_title = excluded.job_title,
        company = excluded.company,
        company_context = excluded.company_context,
        interests = excluded.interests,
        last_contacted_at = excluded.last_contacted_at,
        outreach_status = excluded.outreach_status,
        updated_at = excluded.updated_at
      """,
      (
          payload["first_name"],
          payload["last_name"],
          payload["email"],
          payload["job_title"],
          payload["company"],
          payload["company_context"],
          payload["interests"],
          payload.get("last_contacted_at"),
          payload.get("outreach_status"),
          now,
          now,
      ),
  )
  conn.commit()


def get_profile(conn: sqlite3.Connection) -> AccountProfile:
  row = conn.execute("SELECT * FROM account_profile WHERE id = 1").fetchone()
  if not row:
    raise RuntimeError("No account profile found. Load one with --profile-json first.")
  return AccountProfile(
      full_name=row["full_name"],
      role=row["role"],
      company_name=row["company_name"],
      company_summary=row["company_summary"],
      value_proposition=row["value_proposition"],
      owner_review_email=row["owner_review_email"],
  )


def stale_contacts(conn: sqlite3.Connection, days_since_contact: int, limit: int) -> list[Contact]:
  cutoff = dt.datetime.now(tz=dt.timezone.utc) - dt.timedelta(days=days_since_contact)
  rows = conn.execute(
      """
      SELECT * FROM contacts
      WHERE outreach_status IN ('new', 'reviewed_not_sent', 'no_response')
        AND (
          last_contacted_at IS NULL OR
          datetime(last_contacted_at) <= datetime(?)
        )
      ORDER BY COALESCE(last_contacted_at, '1900-01-01T00:00:00+00:00') ASC
      LIMIT ?
      """,
      (cutoff.replace(microsecond=0).isoformat(), limit),
  ).fetchall()
  return [
      Contact(
          id=row["id"],
          first_name=row["first_name"],
          last_name=row["last_name"],
          email=row["email"],
          job_title=row["job_title"],
          company=row["company"],
          company_context=row["company_context"],
          interests=row["interests"],
          last_contacted_at=row["last_contacted_at"],
      )
      for row in rows
  ]


def draft_email(profile: AccountProfile, contact: Contact) -> tuple[str, str]:
  subject = f"{contact.first_name}, quick idea for {contact.company}"
  body = f"""Hi {contact.first_name},

I noticed your work as {contact.job_title} at {contact.company}, especially around {contact.company_context}. I thought this might be useful.

I lead {profile.company_name} as {profile.role}. We help teams like yours {profile.value_proposition}. Given your interest in {contact.interests}, there may be a practical fit.

To be specific, we'd propose a 2-week pilot that gives your team one measurable win quickly, then lets you decide if it's worth expanding. That lowers the switching risk while creating early momentum.

If helpful, would you be open to a focused 20-minute call next week? I can share a one-page plan tailored to your priorities before we meet.

Best regards,
{profile.full_name}
{profile.role}, {profile.company_name}
"""
  return subject, body


def persist_draft(conn: sqlite3.Connection, contact_id: int, subject: str, body: str) -> None:
  now = utc_now_iso()
  conn.execute(
      "INSERT INTO outreach_drafts (contact_id, subject, body, drafted_at) VALUES (?, ?, ?, ?)",
      (contact_id, subject, body, now),
  )
  conn.execute(
      "UPDATE contacts SET outreach_status = 'pending_owner_review', updated_at = ? WHERE id = ?",
      (now, contact_id),
  )


def build_review_packet(profile: AccountProfile, drafts: Iterable[tuple[Contact, str, str]]) -> tuple[str, str]:
  subject = f"Outreach draft review packet - {dt.date.today().isoformat()}"
  lines = [
      f"Hi {profile.full_name},",
      "",
      "Please review the outreach drafts below before any external send:",
      "",
  ]
  for idx, (contact, draft_subject, draft_body) in enumerate(drafts, start=1):
    lines.extend(
        [
            f"--- Draft {idx} ---",
            f"Recipient: {contact.first_name} {contact.last_name} <{contact.email}>",
            f"Company: {contact.company}",
            f"Subject: {draft_subject}",
            "Body:",
            draft_body,
            "",
        ]
    )

  lines.extend(
      [
          "Reply with the draft number and your edits/approval.",
          "",
          "Regards,",
          "Automated Outreach Assistant",
      ]
  )
  return subject, "\n".join(lines)


def send_email(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    sender_email: str,
    recipient_email: str,
    subject: str,
    body: str,
) -> None:
  msg = EmailMessage()
  msg["From"] = sender_email
  msg["To"] = recipient_email
  msg["Subject"] = subject
  msg.set_content(body)

  with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
    server.starttls()
    server.login(smtp_user, smtp_password)
    server.send_message(msg)


def load_json(path: Path) -> dict:
  return json.loads(path.read_text())


def seed_demo(conn: sqlite3.Connection) -> None:
  profile = AccountProfile(
      full_name="Alex Morgan",
      role="Founder",
      company_name="Northstar Analytics",
      company_summary="We help revenue teams convert more pipeline with data-driven workflows.",
      value_proposition="increase qualified meetings by 20-35% using behavior-based outreach and analytics",
      owner_review_email="alex@example.com",
  )
  upsert_account_profile(conn, profile)

  demo_contacts = [
      {
          "first_name": "Priya",
          "last_name": "Shah",
          "email": "priya.shah@lumina.io",
          "job_title": "VP Revenue Operations",
          "company": "Lumina",
          "company_context": "scaling outbound while maintaining lead quality",
          "interests": "attribution and sales process design",
          "last_contacted_at": "2024-02-10T00:00:00+00:00",
          "outreach_status": "no_response",
      },
      {
          "first_name": "Jordan",
          "last_name": "Lee",
          "email": "jordan.lee@arcadia.tech",
          "job_title": "Head of Demand Gen",
          "company": "Arcadia Tech",
          "company_context": "improving campaign-to-meeting conversion",
          "interests": "experimentation and messaging",
          "last_contacted_at": None,
          "outreach_status": "new",
      },
  ]
  for contact in demo_contacts:
    add_contact(conn, contact)


def main() -> None:
  parser = argparse.ArgumentParser(description="Generate and route outreach drafts for owner review.")
  parser.add_argument("--db", default="outreach.db", help="SQLite database path")
  parser.add_argument("--init-db", action="store_true", help="Initialize database schema")
  parser.add_argument("--seed-demo", action="store_true", help="Load demo profile + contacts")
  parser.add_argument("--profile-json", help="Path to profile JSON")
  parser.add_argument("--contacts-json", help="Path to contacts JSON list")
  parser.add_argument("--days", type=int, default=45, help="Minimum days since contact")
  parser.add_argument("--limit", type=int, default=10, help="Max contacts to draft per run")
  parser.add_argument("--dry-run", action="store_true", help="Print review packet instead of SMTP send")
  parser.add_argument("--smtp-host")
  parser.add_argument("--smtp-port", type=int, default=587)
  parser.add_argument("--smtp-user")
  parser.add_argument("--smtp-password")
  parser.add_argument("--sender-email")

  args = parser.parse_args()

  conn = connect(Path(args.db))

  if args.init_db:
    init_db(conn)

  if args.seed_demo:
    seed_demo(conn)

  if args.profile_json:
    payload = load_json(Path(args.profile_json))
    upsert_account_profile(conn, AccountProfile(**payload))

  if args.contacts_json:
    contacts = load_json(Path(args.contacts_json))
    if not isinstance(contacts, list):
      raise ValueError("contacts json must be a list")
    for contact_payload in contacts:
      add_contact(conn, contact_payload)

  profile = get_profile(conn)
  targets = stale_contacts(conn, days_since_contact=args.days, limit=args.limit)
  if not targets:
    print("No stale contacts found.")
    return

  drafts: list[tuple[Contact, str, str]] = []
  for contact in targets:
    subject, body = draft_email(profile, contact)
    persist_draft(conn, contact.id, subject, body)
    drafts.append((contact, subject, body))

  review_subject, review_body = build_review_packet(profile, drafts)

  if args.dry_run:
    print(f"To: {profile.owner_review_email}")
    print(f"Subject: {review_subject}\n")
    print(review_body)
  else:
    required = [
        args.smtp_host,
        args.smtp_user,
        args.smtp_password,
        args.sender_email,
    ]
    if not all(required):
      raise RuntimeError("SMTP settings are required unless --dry-run is used.")
    send_email(
        smtp_host=args.smtp_host,
        smtp_port=args.smtp_port,
        smtp_user=args.smtp_user,
        smtp_password=args.smtp_password,
        sender_email=args.sender_email,
        recipient_email=profile.owner_review_email,
        subject=review_subject,
        body=review_body,
    )

  conn.commit()
  print(f"Generated {len(drafts)} draft(s) and updated contact statuses.")


if __name__ == "__main__":
  main()
