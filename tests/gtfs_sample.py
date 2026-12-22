"""A tiny invented timetable for tests. The format quirks (padded lines, 8:00:00) copy Renfe's; the trains do not."""
from __future__ import annotations

import io
import zipfile

TABLES = {
    "stops.txt": """stop_id,stop_name
A1,Alba-Norte
A2,Alba-Puerta del Río
B1,Brezo-Santa Ana
B2,Villar de Brezo
C1,Cala
""",
    "routes.txt": """route_id,route_short_name
R1,RAPIDO
""",
    "trips.txt": """route_id,service_id,trip_id,trip_short_name
R1,DAILY,T1,00101
R1,DAILY,T2,00102
R1,DAILY,NIGHT,00199
R1,DAILY,BACK,00201
R1,EXTRA,T3,00103
R1,LONE,L1,00900
""",
    # T1 calls at both Alba stations and lets nobody off at C1. NIGHT leaves Alba after midnight.
    "stop_times.txt": """trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type,drop_off_type
T1,8:00:00,8:00:00,A1,01,0,1
T1,8:10:00,8:15:00,A2,02,0,1
T1,9:00:00,9:01:00,C1,03,0,1
T1,10:30:00,10:30:00,B1,04,1,0
T2,18:00:00,18:00:00,A2,01,0,1
T2,20:15:00,20:15:00,B1,02,1,0
NIGHT,23:00:00,23:00:00,C1,01,0,1
NIGHT,25:10:00,25:12:00,A2,02,0,0
NIGHT,27:40:00,27:40:00,B1,03,1,0
BACK,12:00:00,12:00:00,B1,01,0,1
BACK,14:00:00,14:00:00,A2,02,1,0
T3,13:00:00,13:00:00,A2,01,0,1
T3,15:00:00,15:00:00,B1,02,1,0
L1,07:00:00,07:00:00,A2,01,0,1
L1,09:00:00,09:00:00,B1,02,1,0
""",
    "calendar.txt": """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
DAILY,1,1,1,1,1,1,1,20300101,20300131
LONE,1,1,1,1,1,1,1,20300601,20300601
""",
    # EXTRA runs only on 5 January; nothing DAILY runs on 10 January.
    "calendar_dates.txt": """service_id,date,exception_type
EXTRA,20300105,1
DAILY,20300110,2
""",
}


def make_zip(pad: bool = True, **changes: str | None) -> bytes:
    """changes: a table's new text by name without .txt, or None to leave it out."""
    tables = TABLES | {f"{name}.txt": text for name, text in changes.items()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in tables.items():
            if text is None:
                continue
            if pad:
                text = "".join(f"{line:<120}\n" for line in text.splitlines())
            archive.writestr(name, text)
    return out.getvalue()
