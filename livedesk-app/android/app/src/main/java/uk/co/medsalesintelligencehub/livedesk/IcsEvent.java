package uk.co.medsalesintelligencehub.livedesk;

import android.content.Intent;
import android.provider.CalendarContract;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.List;
import java.util.TimeZone;

/** The few .ics fields "Add to calendar" needs (RFC 5545, as the Hub writes them). */
final class IcsEvent {
    String summary = "", description = "", location = "";
    long begin = -1, end = -1;
    boolean allDay;

    static List<IcsEvent> parse(String text) {
        List<IcsEvent> out = new ArrayList<>();
        String unfolded = text.replace("\r\n ", "").replace("\n ", "").replace("\r\n\t", "");
        IcsEvent cur = null;
        for (String raw : unfolded.split("\r?\n")) {
            String line = raw.trim();
            if (line.equals("BEGIN:VEVENT")) { cur = new IcsEvent(); continue; }
            if (line.equals("END:VEVENT")) { if (cur != null && cur.begin >= 0) out.add(cur); cur = null; continue; }
            if (cur == null) continue;
            int colon = line.indexOf(':');
            if (colon < 0) continue;
            String key = line.substring(0, colon), value = line.substring(colon + 1);
            String name = key.split(";")[0].toUpperCase();
            switch (name) {
                case "SUMMARY": cur.summary = unescape(value); break;
                case "DESCRIPTION": cur.description = unescape(value); break;
                case "LOCATION": cur.location = unescape(value); break;
                case "DTSTART": cur.allDay = !value.contains("T"); cur.begin = time(value); break;
                case "DTEND": cur.end = time(value); break;
                default: break;
            }
        }
        return out;
    }

    static String unescape(String s) {
        return s.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\");
    }

    /** 20261205 (a date, UTC midnight) or 20261205T090000[Z]. */
    static long time(String v) {
        try {
            Calendar c = Calendar.getInstance(v.endsWith("Z") || !v.contains("T") ? TimeZone.getTimeZone("UTC") : TimeZone.getDefault());
            c.clear();
            c.set(Integer.parseInt(v.substring(0, 4)), Integer.parseInt(v.substring(4, 6)) - 1, Integer.parseInt(v.substring(6, 8)));
            if (v.contains("T") && v.length() >= 15) {
                c.set(Calendar.HOUR_OF_DAY, Integer.parseInt(v.substring(9, 11)));
                c.set(Calendar.MINUTE, Integer.parseInt(v.substring(11, 13)));
                c.set(Calendar.SECOND, Integer.parseInt(v.substring(13, 15)));
            }
            return c.getTimeInMillis();
        } catch (Exception e) {
            return -1;
        }
    }

    Intent insertIntent() {
        Intent i = new Intent(Intent.ACTION_INSERT).setData(CalendarContract.Events.CONTENT_URI)
            .putExtra(CalendarContract.Events.TITLE, summary)
            .putExtra(CalendarContract.Events.DESCRIPTION, description)
            .putExtra(CalendarContract.Events.EVENT_LOCATION, location)
            .putExtra(CalendarContract.EXTRA_EVENT_ALL_DAY, allDay)
            .putExtra(CalendarContract.EXTRA_EVENT_BEGIN_TIME, begin);
        if (end > begin) i.putExtra(CalendarContract.EXTRA_EVENT_END_TIME, allDay ? end - 1 : end);
        return i;
    }
}
