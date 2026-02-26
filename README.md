# my-portfolio-dashboard

A lightweight outreach assistant that:

1. Reads your profile + contacts from a SQLite database.
2. Finds people you have not contacted in a while.
3. Drafts personalized professional emails using behavioral-science framing (specificity, risk reduction, and clear CTA).
4. Sends all drafts to **you** for final review.
5. Updates the database so each drafted contact is tracked as `pending_owner_review`.

## Requirements

- Python 3.10+
- SQLite (bundled with Python)

## Quickstart

```bash
python3 app.py --init-db --seed-demo --dry-run
```

This creates `outreach.db`, seeds demo records, generates drafts, and prints the review packet instead of sending via SMTP.

## Run with your own data

### 1) Initialize schema

```bash
python3 app.py --init-db
```

### 2) Load your profile

Create `profile.json`:

```json
{
  "full_name": "Your Name",
  "role": "Founder",
  "company_name": "Your Company",
  "company_summary": "What your company does",
  "value_proposition": "how you help prospects",
  "owner_review_email": "you@yourcompany.com"
}
```

Load it:

```bash
python3 app.py --profile-json profile.json --dry-run
```

### 3) Load contacts

Create `contacts.json` (array):

```json
[
  {
    "first_name": "Jane",
    "last_name": "Doe",
    "email": "jane@acme.com",
    "job_title": "VP Sales",
    "company": "Acme",
    "company_context": "hiring new AEs and improving outbound",
    "interests": "pipeline quality and sales productivity",
    "last_contacted_at": "2024-02-12T00:00:00+00:00",
    "outreach_status": "no_response"
  }
]
```

Load + draft:

```bash
python3 app.py --contacts-json contacts.json --days 60 --limit 20 --dry-run
```

## Send review packet to your inbox

To email the packet to yourself instead of printing:

```bash
python3 app.py \
  --days 45 \
  --smtp-host smtp.yourprovider.com \
  --smtp-port 587 \
  --smtp-user your-smtp-user \
  --smtp-password your-smtp-password \
  --sender-email bot@yourcompany.com
```

The recipient is `owner_review_email` from your profile.

## Notes

- External prospect emails are **not** sent automatically.
- Only a review packet is sent to you.
- Contact status is updated to `pending_owner_review` after draft generation.
