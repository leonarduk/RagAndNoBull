# Live travel lookups over MCP: research and design

Status: proposal, 22 December 2026. No server code exists. The owner still has to choose the source and approve any dependency (see [Decisions needed](#decisions-needed)).

MCP (Model Context Protocol) is a standard way for an AI assistant to call tools in another program. The idea is a small server that looks up live travel information, because `ask` refuses live-data questions: stored pages cannot know tomorrow's trains.

## Summary

- **Start with Renfe's open timetable data.** It is official, free, needs no key, is licensed CC BY 4.0 and is updated daily. Add its live delay and cancellation feed second.
- **It does not contain fares.** "What does tomorrow's Madrid to Seville train ticket cost?" stays refused. The server could say which Renfe trains run tomorrow and when, and that it cannot give the price.
- **No open source of Spanish rail fares was found.** The one documented self-service route found is All Aboard, a ticket seller's API. It needs an account, and its terms for price checks without bookings are unclear.
- **Portugal is on hold.** CP publishes a timetable file, but with no licence.
- **Use the official MCP Python SDK**, as an optional extra, for the protocol only. Hand-write the lookup code.

## How the research was done

Everything was checked on **22 December 2026** on the provider's own pages, unless a row says otherwise. No account was created, no key was obtained and no blocked page was worked around. "Not found" means the page did not say, or could not be read. It does not mean "allowed".

Three sites (CP, Renfe's main website and Aena) say in their legal notices that they do not allow links without permission. Their addresses are given as plain text.

This is a reading of public terms, not legal advice.

## Data sources

### Trains: timetables and live status

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Renfe Data, timetable** ([dataset](https://data.renfe.com/dataset/horarios-de-alta-velocidad-larga-distancia-y-media-distancia)) | High-speed, long and medium-distance timetable as one GTFS zip (about 0.6 MB), updated that day. Excludes commuter (Cercanías) and narrow-gauge (FEVE) trains | Yes. Dataset marked CC BY 4.0. The portal's [legal terms](https://data.renfe.com/legal) allow commercial and non-commercial reuse. Cite the source, give the last-update date, do not distort the data or imply Renfe's endorsement | Free, no key. Rate limit: not found. The portal's [robots.txt](https://data.renfe.com/robots.txt) asks for 10 seconds between requests |
| **Renfe Data, live trip updates** ([dataset](https://data.renfe.com/dataset/horarios-viaje-alta-velocidad-larga-media-distancia)) | Delays, cancellations and skipped stops for the same trains, as JSON or protobuf, refreshed every 30 seconds | As above | Free, no key. Limit: not found. The response allows caching for 30 seconds |
| **Renfe Data, commuter timetable** ([dataset](https://data.renfe.com/dataset/horarios-cercanias)) | Cercanías and Rodalies timetable, about 15 MB zipped and 284 MB unpacked ([Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-2653)) | As above | Free, no key |
| **Spain's National Access Point (NAP)** ([licence](https://nap.transportes.gob.es/licencia-datos)) | Many operators' files, including [Ouigo's timetable](https://mobilitydatabase.org/feeds/gtfs/mdb-2785). An iryo timetable was not found | Yes. Reuse allowed. Show "Powered by MITRAMS" with a link, and keep the data up to date. If the original source has stricter terms, those apply | Free. [Account and key needed](https://mobilitydatabase.org/feeds/gtfs/mdb-2785) to download. No number given for limits, but abusive use can be blocked |
| **CP, Portugal** (`publico.cp.pt/gtfs/gtfs.zip`) | Official timetable file, updated that day | **Unclear.** CP's entry on [Portugal's access point](https://nap-portugal.imt-ip.pt/nap/multimodalsupplydetail/176) says "Sem licença - Sem contrato" (no licence, no contract). CP's website notice (`cp.pt/info/en/legal`) allows personal use only and bans reproduction without written permission | Free, no key. Limits: not found |
| **Transitous** ([API policy](https://transitous.org/api/)) | Community journey planner across Europe, including [Renfe data](https://transitous.org/sources/) | **Not for this project as it stands.** It requires an open-source licence. PolyForm Noncommercial is not one | Free, no key. Requires contact details in each request |
| **Adif** (runs the tracks and stations) | Live departures on its website; an official API was not found | Not found: its legal page refused an automated request (HTTP 403), and that was respected | Not found |

### Train fares

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Renfe Data** | **No fares dataset** among the portal's [44 datasets](https://data.renfe.com/api/3/action/package_search?rows=100) | n/a | n/a |
| **Renfe website** (`renfe.com`) | Sells tickets | No. The legal notice (`/es/es/ayuda/informacion-legal-viajeros/nuestra-web`) bans use or reproduction of its content without permission. It has no reuse licence | n/a |
| **All Aboard** ([docs](https://allaboard.eu/docs)) | A ticket seller's API. It covers [Renfe](https://allaboard.eu/operators/spain), and `journeyOffer` [returns live prices](https://allaboard.eu/docs/mcp/tools). Iryo and Ouigo: not found on its Spain page. It also runs its own MCP server | Automated use is the purpose. Whether price checks without bookings are allowed: not found in its [customer terms](https://allaboard.eu/terms-and-conditions), which cover bookings | [Account and key needed](https://allaboard.eu/docs/intro/getting-started). [Commercial terms are agreed per client](https://allaboard.eu/docs/payments/fees). Limits: not found |
| **Trainline** ([terms](https://www.thetrainline.com/terms)) | Compares operators | **No.** Bans robots, scrapers and AI tools it has not permitted | n/a |
| **Omio** | Compares operators | Not found: the terms page refused an automated request (HTTP 403) | Not found |
| **iryo, Ouigo** | Sell their own tickets | Not found: iryo's page returned HTTP 403, and Ouigo's legal page was not located. No public fares API found | Not found |

All Aboard has one catch. Its basic key permission [includes creating orders](https://allaboard.eu/docs/intro/scopes). Paying needs a further permission, but a "lookups only" server would have to enforce that itself by containing no ordering code.

### Disruption notices

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Renfe Data, alerts** ([dataset](https://data.renfe.com/dataset/incidencias-avisos)) | Notices for **commuter trains only**, such as broken lifts and replacement buses. Text is in Spanish. Refreshed every 20 seconds | As for Renfe above | Free, no key |
| **Renfe Data, live trip updates** | For long-distance trains, cancellations and delays but no reasons | As above | Free, no key |

No open feed of strikes or planned long-distance disruption was found for either country.

### Flights

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Amadeus Self-Service** | Used to offer flight prices | [Reported closed in July 2026](https://geekflare.com/guides/flight-booking-api/) (secondary source; Amadeus's [developer page](https://developers.amadeus.com/) could not be read as text) | n/a |
| **Duffel** ([pricing](https://duffel.com/pricing)) | Flight offers with prices, for businesses that sell flights | Built for selling. Lookup-only use: not checked | Account needed. Searches beyond 1,500 per order cost $0.005 each, and this project would never place an order |
| **FlightAware AeroAPI** ([pricing](https://www.flightaware.com/commercial/aeroapi/), [personal licence](https://www.flightaware.com/commercial/aeroapi/AeroAPI_Personal_License_Jul2026_v2.pdf)) | Flight status, no fares | Personal and academic use only. Raw data may be kept for 30 days at most, so recorded responses could not stay in this repo | Account and key needed. Up to $5 of use free per month; 10 result sets a minute |
| **aviationstack** ([pricing](https://aviationstack.com/pricing)) | Flight status, no fares | Free plan is non-commercial | Key needed. 100 requests a month free |
| **Aena** (Spanish airports, `aena.es/en/legal-notice.html`) | Flight times on its website | No. Bans any use of its content without written permission. A public API was not found | n/a |

Flights are not worth starting with: every usable option needs an account.

## Recommendation: Renfe open data

It is the only source found that is official, clearly licensed, free, key-free and about the motivating route.

| Question | With Renfe data |
|---|---|
| Which Renfe trains run from Madrid to Seville tomorrow, and when? | **Yes**, from the timetable |
| When is the last Renfe train on Friday? How long does it take? | **Yes** |
| Is a train that is running today late or cancelled? | **Yes, in stage 2**, for today only |
| **What does tomorrow's Madrid to Seville ticket cost?** | **No.** No fares. Refuse the price, and offer the train times |
| Are there seats left? | **No** |
| What about iryo and Ouigo on the same route? | **No.** Each answer must say it covers Renfe only |
| Will my train be late tomorrow? Is there a strike? | **No** |
| Trains inside Portugal? | **No**, until CP confirms a licence |

### What was checked, and what was not

- **Dates covered.** [Transitland](https://www.transit.land/feeds/f-ez-renfeoperadora), which archives this file daily, lists service from 20 December 2026 to 29 September 2027 in its 21 December copy. An end date that far ahead does not prove that every train is loaded that far.
- **The timetable file was not opened**, only its published details. The first build step is to download it and check Madrid to Seville by hand against Renfe's website.
- **The live feed was read once**, at 10:12 UTC. It held 212 updates, all for 21 or 22 December and 31 of them cancellations. So it says nothing about tomorrow.
- **The live feed can contradict itself.** Five trains were listed as both cancelled and running; two of them (004381 and 004382) as 18 minutes late. The server must report such a conflict, not pick a side.
- **Past gaps.** The [Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-2620) archive shows copies from December 2025 whose dates covered a single day. The server must check that the requested date is inside the file's range.

## Design

### Shape

```
AI assistant  <-- MCP over stdio -->  MCP server (thin)
                                        |-- train_times   --> timetable reader --> Renfe open data
                                        |-- ask_documents --> existing answer code (unchanged)
```

- The server runs on this computer and talks over standard input and output (stdio). It opens no network port, so it needs no login.
- `ask` and `POST /ask` do not change. They still refuse live questions, so the refusal baselines stay valid. The assistant chooses between the tools.
- The timetable reader handles GTFS, a common public format, and has no Renfe-specific code. The source's address, licence, credit line, time zone and station names go in a new `travel/live.yaml`. This keeps the rule that a new corpus needs a new folder and no code changes.

### Tools

| Tool | Expose? | Why |
|---|---|---|
| `train_times` | **Yes, first** | The live lookup |
| `ask_documents` | **Yes** | Wraps the existing `ask`, keeping its citations and refusals. The assistant can combine a rule with a train time and still show which is which |
| `train_status` | Later (stage 2) | Delays and cancellations today |
| `search` | **No, for now** | Returns raw page text, which skips the citation check and refusals, and would pass on Renfe web pages that have no reuse licence |
| A fares tool | **No** | No source. A tool that always fails would invite the assistant to guess |

**`train_times` input:** `origin`, `destination`, `date` (`YYYY-MM-DD`), and optional `after` (`HH:MM`). The assistant turns "tomorrow" into a date, and the result repeats the date so a mistake is visible. If a name matches several stations, the tool returns the choices and does not guess.

**Output** (invented values):

```json
{
  "status": "found",
  "kind": "live_lookup",
  "date": "2026-12-23",
  "origin": "Example A",
  "destination": "Example B",
  "trains": [
    {"train": "00000", "service": "AVE", "departs": "09:00", "arrives": "11:30"}
  ],
  "not_included": ["fares", "seat availability", "other train companies", "delays"],
  "source": {
    "name": "Renfe Data: high-speed, long and medium-distance timetable",
    "url": "https://data.renfe.com/dataset/horarios-de-alta-velocidad-larga-distancia-y-media-distancia",
    "credit": "Origen de los datos: Renfe Operadora",
    "licence": "CC BY 4.0",
    "source_updated_at": "2026-12-22T00:08:38Z",
    "fetched_at": "2026-12-22T10:15:00Z",
    "looked_up_at": "2026-12-22T10:20:00Z"
  }
}
```

There are two times because the timetable file is kept locally and reused for up to 24 hours: `fetched_at` is the download and `looked_up_at` is the question. If a newer file cannot be fetched after 24 hours, the lookup fails rather than using the old one.

`ask_documents` returns what `POST /ask` returns today, plus `"kind": "stored_documents"`. Its sources have a `retrieved_on` date. The two kinds of evidence are never merged into one result.

### When a lookup cannot answer

| Case | `status` | What the assistant gets |
|---|---|---|
| Date outside the file, or no direct train | `not_found` | Which of the two it was. Never "there are no trains" |
| Station unknown or ambiguous | `need_station` | The matching station names |
| Source down, slow, changed format or too old | `lookup_failed` | Today's refusal message from `travel/settings.yaml`, and MCP's error flag (`isError`) |
| A price or seat question | n/a | `not_included`, the tool description and `ask_documents` all say prices are not available |

The first two are correct results, not errors, in line with the existing choice that refusals return HTTP 200. The MCP specification lists API failures as [tool errors](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), so only `lookup_failed` sets the flag. A failed lookup never falls back to stored documents or to an estimate.

One limit: the server controls what it returns, not what the assistant then writes. `ask` can reject an uncited answer, but an MCP server cannot.

### Treating returned text as data

Text from outside could contain instructions aimed at the assistant (prompt injection).

- **Return fields, not pages.** Times, dates and train numbers are parsed and checked. Anything that does not parse is dropped or fails the lookup.
- **Limit free text.** Station and service names get a length limit and lose control characters. Stage 1 has no other free text.
- **Alerts are riskier**, because they are free text. If added later, they go in a field labelled as a quotation from the source.
- **Fixed addresses.** The server only contacts addresses in `travel/live.yaml`. No tool accepts a URL, and a redirect to another host is refused.
- **Limit downloads.** Set a timeout, a maximum size, and a maximum unpacked size for the zip. Read it in memory, never extracting to paths it names.
- **No harmful actions available.** There are no tools that write, book, pay or log in. Renfe needs no key; any later key comes from an environment variable and is never logged or returned.

Cleaning text reduces the risk but cannot remove it. The stronger protection is that these tools can only look things up.

### Testing offline

- **Recorded responses.** A tiny timetable (a few stations and trains) sits in `tests/`. CC BY 4.0 allows this if credited, but a hand-made file in the same format is simpler and makes edge cases easy. Add one small, credited extract of real data to catch format surprises.
- **Fixed clock and fake downloader**, both passed in, so no test uses the network or today's date.
- **Cases:** a normal day; a date added or removed by an exception; a train after midnight (GTFS writes 25:10 for 01:10); a date outside the file; the wrong direction; an ambiguous station; a timeout; a broken or oversized zip; a stale file; and a station name containing an instruction, which must come back as plain, shortened text.
- **Server tests.** Check the tool list and one call per tool through the SDK's [in-memory client](https://py.sdk.modelcontextprotocol.io/get-started/testing/).
- **One optional live check**, marked `service` so it is skipped by default, to notice if Renfe changes the format.
- The golden set is not used. Live answers change, so they have no fixed right answer.

### SDK or hand-written protocol?

| | Official SDK (`mcp` 2.4.0) | Hand-written |
|---|---|---|
| Code to maintain | Little: a typed function becomes a tool | More: message handling, version checks, tool schemas and errors, for stdio only |
| Protocol versions | Supports the current version and [earlier ones](https://py.sdk.modelcontextprotocol.io/run/legacy-clients/) | We would handle both. The [July 2026 version](https://modelcontextprotocol.io/specification/2026-07-28/changelog) removed the opening handshake that older clients rely on |
| Dependencies | [MIT licence, Python 3.11+](https://pypi.org/project/mcp/). A trial install on Windows listed 29 packages including itself, among them a web server and cryptography that stdio does not need | None |
| What it teaches | How to design good tools | How the protocol works |

**Recommendation: the SDK**, as an optional extra (`pip install -e '.[mcp]'`) pinned to `mcp>=2.4,<3`. The project hand-rolls the parts it exists to teach, such as chunking and retrieval. MCP is plumbing whose value is working with other people's programs, and it changed substantially this year. The lookup code stays hand-written with the standard library and never imports the SDK, so it can be tested without it and the choice can be reversed.

The cost is real: 29 packages, against the two the project needs today. If that is too many, a hand-written stdio server is feasible, but it should be tested against the assistant it will be used with.

### Build order

Each step is one reviewable change.

1. Download the timetable once and check Madrid to Seville by hand. Stop if it is wrong or incomplete.
2. Timetable reader with offline tests.
3. Downloader with the 24-hour cache, limits and failure cases.
4. MCP server with `train_times`.
5. Add `ask_documents`.
6. Stage 2: `train_status`.

## Decisions needed

1. **Source:** start with Renfe's open timetable, accepting that ticket prices stay refused?
2. **Dependency:** approve the MCP Python SDK as an optional extra?
3. **Fares:** leave them out for now, or ask All Aboard whether lookup-only use is allowed? The owner would have to make contact and create any account.
4. **Portugal:** leave out, or ask CP (`institucional@cp.pt`) for permission to reuse its timetable?
