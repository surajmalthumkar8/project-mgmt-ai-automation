# Team Meeting Dashboard

Static, single-file HTML dashboard showing upcoming meetings with countdowns, timezone conversion, live status badges, and meeting notes. Deployable to Cloudflare Workers (or any static host).

## What it does

- **Meeting grid** — responsive cards with agenda, host, tags, join link
- **Countdowns** — per-meeting countdown to start, plus live "in progress" state
- **Timezone handling** — each meeting has its native timezone; display converts to the viewer's local time
- **Live status badges** — `NEXT UP`, `UPCOMING`, `LIVE NOW`, `PASSED`
- **Meeting notes timeline** — past meeting summaries as a vertical timeline
- **Dark theme** — GitHub-inspired palette
- **Google Calendar export** — one-click link to add any meeting to GCal

## Setup

Two ways to deploy:

### Option 1: Open locally

```bash
# From this directory
python -m http.server 8000
# visit http://localhost:8000
```

### Option 2: Cloudflare Workers

```bash
# Install wrangler if you haven't
npm install -g wrangler

# From this directory, create wrangler.toml and deploy
wrangler pages deploy .
```

## Customizing

Edit the `MEETINGS` and `MEETING_NOTES` arrays in `index.html` (around lines 220-300). Each meeting object:

```js
{
    id: "unique-id",
    title: "Meeting Title",
    description: "Short description",
    recurring: true,                        // or false for one-off
    daysOfWeek: [1, 2, 3, 4, 5],            // 0=Sun ... 6=Sat (recurring only)
    // date: "2026-04-15",                  // ISO date (one-off only)
    hour: 9, minute: 0,                     // 24hr format
    timezone: "UTC",                        // IANA timezone
    durationMinutes: 60,
    meetingLink: "https://...",             // Zoom / Meet / Teams
    tags: ["Weekly", "Engineering"],
    host: "Team Lead",
    notes: [                                // shown as agenda bullets
        "Discussion topic 1",
        "Discussion topic 2"
    ]
}
```

## Design patterns

- **Vanilla JS, no build step** — edit HTML, refresh, done
- **Responsive grid** with `grid-template-columns: repeat(auto-fill, minmax(360px, 1fr))`
- **`font-variant-numeric: tabular-nums`** on countdowns for stable layout
- **Status-driven styling** — different border colors, pulse animation on LIVE
- **Pure client-side timezone math** — no server required

## Portfolio value

Clean, readable codebase showing:
- Modern CSS grid / responsive design
- Date/time handling with native `Intl` APIs
- Component-less composition (just template literals)
- Dark theme design system (GitHub palette)
- Real-time UI updates without a framework
