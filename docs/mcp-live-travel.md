# Live travel lookups over MCP: research and design

Status: built, 22 December 2026: `train_times`, `weather_forecast` and `ask_documents`. `train_status` was added on 23 December 2026. The owner chose Renfe's open timetable and the MCP Python SDK, and then asked for weather.

MCP (Model Context Protocol) is a standard way for an AI assistant to call tools in another program. The idea is a small server that looks up live travel information, because `ask` refuses live-data questions: stored pages cannot know tomorrow's trains.

## Using it

Install the optional packages with `pip install -e '.[mcp]'`. Then set your assistant to start this command from the repository folder:

```
python -m app mcp travel
```

Train times, delays and weather work straight away. `ask_documents` also needs the index and models that `ask` uses. The log goes to stderr, because stdout carries the protocol.

## Summary

- **Trains use Renfe's open timetable data.** It is official, free, needs no key, is licensed CC BY 4.0 and is updated daily. Its live feed adds today's delays and cancellations.
- **Weather uses Open-Meteo.** It needs no key and covers both countries.
- **There are no fares.** "What does tomorrow's Madrid to Seville train ticket cost?" stays refused. The server says which Renfe trains run tomorrow and when, and that it cannot give the price.
- **No open source of Spanish rail fares was found.** The one documented self-service route found is All Aboard, a ticket seller's API. It needs an account, and its terms for price checks without bookings are unclear.
- **Portugal is on hold.** CP publishes a timetable file, but with no licence.
- **The official MCP Python SDK** handles the protocol, as an optional extra. The lookup code is hand-written.

## How the research was done

Everything was checked on **22 December 2026** on the provider's own pages, unless a row says otherwise. No account was created, no key was obtained and no blocked page was worked around. "Not found" means the page did not say, or could not be read. It does not mean "allowed".

Three sites (CP, Renfe's main website and Aena) say in their legal notices that they do not allow links without permission. Their addresses are given as plain text.

This is a reading of public terms, not legal advice.

## Data sources

### Trains: timetables and live status

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Renfe Data, timetable** ([dataset](https://data.renfe.com/dataset/horarios-de-alta-velocidad-larga-distancia-y-media-distancia)) | High-speed, long and medium-distance timetable as one GTFS zip (about 0.6 MB), updated that day. Excludes commuter (Cercanías) and narrow-gauge (FEVE) trains | Yes. Dataset marked CC BY 4.0. The portal's [legal terms](https://data.renfe.com/legal) allow commercial and non-commercial reuse. Cite the source, give the last-update date, do not distort the data or imply Renfe's endorsement | Free, no key. Rate limit: not found. The portal's [robots.txt](https://data.renfe.com/robots.txt) asks for 10 seconds between requests |
| **Renfe Data, live trip updates** ([dataset](https://data.renfe.com/dataset/horarios-viaje-alta-velocidad-larga-media-distancia)) | Delays, cancellations and skipped stops for the same trains, as JSON or protobuf, refreshed every 30 seconds. **Used by `train_status`** | Yes. Checked again on 23 December 2026: the dataset is marked CC BY 4.0, and the portal's legal terms are as above | Free, no key. Limit: not found. The response allows caching for 30 seconds |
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

### Weather

| Source | What it offers | Automated use and licence | Cost, key, limits |
|---|---|---|---|
| **Open-Meteo** ([terms](https://open-meteo.com/en/terms), [licence](https://open-meteo.com/en/licence)) | Forecasts for any place, built from national weather services' models. On the day checked, it accepted dates up to 15 days ahead | Yes, for non-commercial use, such as sites without adverts or subscriptions. CC BY 4.0, with a link beside the data | Free, no key. Under 10,000 requests a day, 5,000 an hour and 600 a minute |
| **AEMET**, Spain ([legal notice](https://www.aemet.es/en/nota_legal), [open data](https://opendata.aemet.es/centrodedescargas/inicio)) | Official Spanish forecasts and warnings | Yes. Reuse allowed, including commercial. Cite AEMET and give the last-update date | Key needed. Limits: not checked |
| **IPMA**, Portugal ([API](https://api.ipma.pt/)) | Official Portuguese city forecasts, and warnings up to 3 days ahead | Its [site terms](https://www.ipma.pt/pt/siteinfo/index.html) allow free use that is not for profit, citing the source. It asks users to tell it by email | Free, no key seen. Limits: not found |
| **MET Norway** ([terms](https://api.met.no/doc/TermsOfService)) | Forecast service; coverage of Spain and Portugal not checked | Yes. CC BY 4.0 | Free, no key. Each request must identify the application and how to contact its owner |

**Open-Meteo is used** because one key-free source covers both countries. A paid plan would be needed if this project ever became commercial. It does not carry the official weather warnings, and the tool says so. AEMET and IPMA would be the sources for those.

## Trains: why Renfe open data

It is the only source found that is official, clearly licensed, free, key-free and about the motivating route.

| Question | With Renfe data |
|---|---|
| Which Renfe trains run from Madrid to Seville tomorrow, and when? | **Yes**, from the timetable |
| When is the last Renfe train on Friday? How long does it take? | **Yes** |
| Is a train that is running today late or cancelled? | **Yes, for today only**, when Renfe has reported on it |
| **What does tomorrow's Madrid to Seville ticket cost?** | **No.** No fares. Refuse the price, and offer the train times |
| Are there seats left? | **No** |
| What about iryo and Ouigo on the same route? | **No.** Each answer must say it covers Renfe only |
| Will my train be late tomorrow? Is there a strike? | **No** |
| Trains inside Portugal? | **No**, until CP confirms a licence |

### What was checked, and what was not

- **The timetable really covers about a month.** The file lists dates up to 29 September 2027, but trains drop from about 1,500 a day on 24 January 2027 to 3 the next day. Trusting the file's dates would have meant saying "no trains" for February. So a day with less than a quarter of the busiest day's trains counts as "not published yet".
- **Madrid to Seville was checked two ways.** The server and a separate script found the same 13 direct trains for 23 December 2026. **Still to do:** compare them by hand with Renfe's website, which its terms do not let a program read.
- **File quirks.** Renfe pads every line with spaces and writes `8:30:00` without a leading zero. Some stops let passengers on but not off, and the reader respects that.
- **The live feed was first read on 22 December**, at 10:12 UTC. It held 212 updates, 31 of them cancellations.
- **The live feed can contradict itself.** Five trains were listed as both cancelled and running; two of them (004381 and 004382) as 18 minutes late. `train_status` reports such a conflict and does not pick a side.
- **The date in a trip id is not the travel date.** It is the first day of that trip's timetable period, and the ids change when Renfe publishes a new file each night. On 23 December, that day's timetable matched 204 of 205 updates, and the day before's matched 23. An earlier version of this page took those dates for travel dates.
- **The feed's clock times look about an hour early** compared with the timetable plus the delay. Only the delay is used.
- **`train_status` was run once against the live feed**, on 23 December at 20:49 UTC, with a day-old timetable. It noticed the mismatch, downloaded the new timetable, and gave delays for 2 of the 13 Madrid to Seville trains. The other 11 had no report. **Still to do:** compare a delay by hand with Renfe's website.

## Design

### Shape

```
AI assistant  <-- MCP over stdio -->  MCP server (thin)
                                        |-- train_times      --> timetable reader --> Renfe open data
                                        |-- train_status     --> live feed + timetable -> Renfe open data
                                        |-- weather_forecast --> forecast reader  --> Open-Meteo
                                        |-- ask_documents    --> existing answer code (unchanged)
```

- The server runs on this computer and talks over standard input and output (stdio). It opens no network port, so it needs no login.
- `ask` and `POST /ask` do not change. They still refuse live questions, so the refusal baselines stay valid. The assistant chooses between the tools.
- The timetable reader handles GTFS, a common public format, and has no Renfe-specific code. The source's address, licence, credit line and station names are in `travel/live.yaml`. This keeps the rule that a new corpus needs a new folder and no code changes.

### Tools

| Tool | Expose? | Why |
|---|---|---|
| `train_times` | **Yes** | Scheduled direct trains between two places on one date |
| `weather_forecast` | **Yes** | The forecast for one place in Spain or Portugal on one day |
| `ask_documents` | **Yes** | Wraps the existing `ask`, keeping its citations and refusals. The assistant can combine a rule with a train time and still show which is which |
| `train_status` | **Yes** | Delays and cancellations of today's direct trains |
| `search` | **No, for now** | Returns raw page text, which skips the citation check and refusals, and would pass on Renfe web pages that have no reuse licence |
| A fares tool | **No** | No source. A tool that always fails would invite the assistant to guess |

**`train_times` input:** `origin`, `destination`, `date` (`YYYY-MM-DD`), and optional `after` (`HH:MM`). The assistant turns "tomorrow" into a date, and the result repeats the date so a mistake is visible. City names such as Madrid stand for their main stations, listed in `travel/live.yaml`, and each train shows the station it uses. If another name matches several stations, the tool returns the choices and does not guess.

**`train_status` input:** the same as `train_times`, but `date` must be today. Asking for the date means that a question about Friday is refused, not answered with today's delays. Each train has a `state`:

| `state` | Meaning |
|---|---|
| `running` | Running, with the latest `delay_minutes`. 0 or less is on time or early |
| `cancelled` | Cancelled |
| `not_stopping_here` | Running, but not stopping at one of the two stations |
| `unclear` | The reports disagree, or say something the code does not know |
| `no_report` | Nothing reported. **This does not mean on time**: the train may not have left, or may have arrived |

- **It checks that the feed fits the timetable.** If fewer than 80% of the feed's trips are in the timetable, it downloads a newer one. If that does not fit either, the lookup fails. Otherwise a mismatch would look like "no delays".
- **It does not answer around midnight** (22:00 to 02:00 UTC). A cancellation has no date in the feed, so just after midnight it could be yesterday's.
- **A feed more than 10 minutes old fails the lookup.**
- **The trip agent does not use it.** Its report is for planning a trip, often on another day.

**`weather_forecast` input:** `place` and `date`. The result names the region and country, so a mix-up between places is visible. The place name is sent to Open-Meteo.

**Output** (invented values):

```json
{
  "status": "found",
  "kind": "live_lookup",
  "date": "2026-12-23",
  "total": 1,
  "trains": [
    {"train": "00000", "service": "AVE", "from": "Example A Central", "to": "Example B",
     "departs": "09:00", "arrives": "11:30", "arrives_on": "2026-12-23", "minutes": 150}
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

There are two times because the timetable file is kept locally and reused for up to 24 hours: `fetched_at` is the download and `looked_up_at` is the question. If a newer file cannot be fetched after 24 hours, the lookup fails rather than using the old one. Forecasts are reused for 30 minutes, and the live feed for 30 seconds.

`ask_documents` returns what `POST /ask` returns today, plus `"kind": "stored_documents"` and without the quotes from each page. Many assistants run on hosted models, and Renfe's website does not allow its text to be reused. The answer itself, in the model's own words, is still passed on. Its sources have a `retrieved_on` date. The two kinds of evidence are never merged into one result.

### When a lookup cannot answer

| Case | `status` | What the assistant gets |
|---|---|---|
| Date outside the file, or no direct train | `not_found` | Which of the two it was. Never "there are no trains" |
| Delays for another day, or asked around midnight | `not_found` | Which of the two it was |
| Station or place unknown, or station ambiguous | `need_station`, `need_place` | The matching station names, if any |
| A date or place that is not valid | `invalid_request` | What to correct |
| Source down, slow, changed format or too old, or a feed that does not fit the timetable | `lookup_failed` | Today's refusal message from `travel/settings.yaml`, and MCP's error flag (`isError`) |
| A price or seat question | n/a | `not_included`, the tool description and `ask_documents` all say prices are not available |

`not_found` and the "need" results are correct results, not errors, in line with the existing choice that refusals return HTTP 200. The MCP specification lists API failures as [tool errors](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), and invalid input too, so only `lookup_failed` and `invalid_request` set the flag. `ask_documents` sets it when the index or models are not available. A failed lookup never falls back to stored documents or to an estimate.

One limit: the server controls what it returns, not what the assistant then writes. `ask` can reject an uncited answer, but an MCP server cannot.

### Treating returned text as data

Text from outside could contain instructions aimed at the assistant (prompt injection).

- **Return fields, not pages.** Times, dates and train numbers are parsed and checked. Anything that does not parse is dropped or fails the lookup.
- **Limit free text.** Station, place and service names get a length limit and lose control characters. No other free text from a source is returned.
- **Alerts are riskier**, because they are free text. If added later, they go in a field labelled as a quotation from the source.
- **Fixed addresses.** The server only contacts addresses in `travel/live.yaml`. No tool accepts a URL, and a redirect to another host is refused.
- **Limit downloads.** Set a timeout, a maximum size, and a maximum unpacked size for the zip. Read it in memory, never extracting to paths it names.
- **No harmful actions available.** There are no tools that write, book, pay or log in. Neither source needs a key; any later key comes from an environment variable and is never logged or returned.

Cleaning text reduces the risk but cannot remove it. The stronger protection is that these tools can only look things up.

### Testing offline

- **Recorded responses.** `tests/` holds a tiny invented timetable and invented forecast replies in the sources' real formats, including Renfe's quirks. Invented data makes edge cases easy and needs no licence. It cannot notice a change at the source.
- **Fixed clock and fake downloader**, both passed in, so no test contacts a source.
- **Cases:** a normal day; a date added or removed by an exception; a train after midnight (GTFS writes 25:10 for 01:10); a date outside the file; the wrong direction; an ambiguous station; a timeout; a broken or oversized zip; a stale file; and a station name containing an instruction, which must come back as plain, shortened text.
- **Server tests.** Check the tool list and one call per tool through the SDK's [in-memory client](https://py.sdk.modelcontextprotocol.io/get-started/testing/).
- **The real command** is started once as a separate process, to check that nothing but the protocol reaches stdout.
- **Not built:** an optional live check, skipped by default, to notice if a source changes its format.
- The golden set is not used. Live answers change, so they have no fixed right answer.

### SDK or hand-written protocol?

| | Official SDK (`mcp` 2.4.0) | Hand-written |
|---|---|---|
| Code to maintain | Little: a typed function becomes a tool | More: message handling, version checks, tool schemas and errors, for stdio only |
| Protocol versions | Supports the current version and [earlier ones](https://py.sdk.modelcontextprotocol.io/run/legacy-clients/) | We would handle both. The [July 2026 version](https://modelcontextprotocol.io/specification/2026-07-28/changelog) removed the opening handshake that older clients rely on |
| Dependencies | [MIT licence, Python 3.11+](https://pypi.org/project/mcp/). A trial install on Windows listed 29 packages including itself, among them a web server and cryptography that stdio does not need | None |
| What it teaches | How to design good tools | How the protocol works |

**Decision: the SDK**, as an optional extra (`pip install -e '.[mcp]'`) pinned to `mcp>=2.4,<3`. The project hand-rolls the parts it exists to teach, such as chunking and retrieval. MCP is plumbing whose value is working with other people's programs, and it changed substantially this year. The lookup code stays hand-written with the standard library and never imports the SDK, so it can be tested without it and the choice can be reversed.

The cost is 29 packages, against the two the rest of the project needs. Only `app/mcp_server.py` imports the SDK, so a hand-written server could still replace it.

### Using other providers' MCP servers

Our server could also be a client of someone else's MCP server and pass results on. The SDK includes a client.

- **When it is worth it:** when our rules must be enforced on the result, such as showing the source and time, or allowing lookups only.
- **When it is not:** otherwise the assistant can connect to the other server itself, with less code in between.
- **Rules if we do it:** name each allowed tool in the configuration and ignore the rest, never pass on the other server's instructions or tool descriptions, check its results like any other outside data, and check its terms first.
- **Example:** All Aboard's server has a read-only query tool, but also [one that can create orders](https://allaboard.eu/docs/mcp/tools). Only the first could be allowed. It needs an account.

None is used today.

### Possible next steps

1. Compare one day's Madrid to Seville trains with Renfe's website by hand.
2. Compare one of today's delays with Renfe's website by hand.
3. Official weather warnings from AEMET and IPMA.

## Decisions still open

1. **Fares:** leave them out, or ask All Aboard whether lookup-only use is allowed? The owner would have to make contact and create any account.
2. **Portuguese trains:** leave them out, or ask CP (`institucional@cp.pt`) for permission to reuse its timetable?
