# openmiao

openmiao is a lightweight, self-hosted small-business assistant built to feel helpful, practical, and low-friction ( =^･ω･^= ).

it exists for owners who are doing everything at once and need real support, not another complicated dashboard.

## positioning

openmiao is your "extra set of hands" for day-to-day operations:
- keep revenue data organized
- create and edit spreadsheets fast
- surface what changed in the business
- help you decide what to do next

it is designed to be simple to run, simple to manage, and easy to trust.

## why this should exist

most tools are either:
- too enterprise and heavy for small teams
- too generic to understand real owner workflows
- too scattered across chat, sheets, and reporting

openmiao combines those workflows into one assistant that speaks plainly, stays lightweight, and helps owners move faster without adding overhead.

## who it is for

openmiao is for small business owners and tiny teams who:
- run revenue out of csv/xlsx files
- need quick insight, not long analyst reports
- want proactive daily help with alerts and summaries
- prefer self-hosted tools they can control

## what it does

openmiao helps you:
- create/read/write/preview local spreadsheets (csv/xlsx)
- import revenue exports (including stripe/pos-style csv formats)
- calculate practical kpis (gross/net revenue, trend deltas, run rate)
- detect anomalies and flag drops/spikes
- generate daily digests with concrete next actions
- use a web dashboard and chat workflows (including whatsapp-focused delivery)

## why owners choose it

- lightweight architecture, easy to understand
- fast setup with guided onboarding
- friendly, no-jargon output (but still operationally useful)
- high leverage for solo operators and lean teams ( ฅ^•ﻌ•^ฅ )

## brief origin

openmiao is built from a fork of the nanobot project, then focused specifically on small-business operations and revenue workflows.

## quick start

```bash
pip install -e .
openmiao onboard
openmiao revenue import --path ./revenue.csv
openmiao web
```

then open the dashboard, ask for a digest, and let openmiao help run the boring-but-critical parts of your business.
