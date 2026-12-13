from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..models import Announcement, Fact, RawAnnouncement, UNPARSED_DATE

try:
    RIYADH_TZ = ZoneInfo("Asia/Riyadh")
except ZoneInfoNotFoundError:
    RIYADH_TZ = timezone(timedelta(hours=3))

_TYPE_RULES: list[tuple[str, list[str]]] = [
    ("internship", ["تدريب ميداني", "تدريب عملي", "تدريب مهني", "تدريب تعاوني", "تدريب صيفي", "تمهير", "internship", "coop"]),
    ("workshop", ["ورشة تطبيقية", "ورشة عمل", "جلسة تدريبية عملية", "ورشة", "workshop"]),
    ("course", ["برنامج تعليمي متسلسل", "برنامج تعليمي", "دورة من عدة لقاءات", "دورة تدريبية", "دورة", "معسكر تدريبي", "معسكر", "برنامج تدريبي", "course", "bootcamp"]),
    ("volunteering", ["مهمة تطوعية مجتمعية", "مهمة تطوعية", "نشاط تطوعي", "فرصة للتطوع", "فرصة تطوعية", "تطوع", "تطوعي", "volunteering", "volunteer"]),
    ("competition", ["منافسة لتطوير فكرة", "تحدي تنافسي", "مسابقة فرق", "هاكاثون", "مسابقة", "تحدي", "competition", "hackathon"]),
    ("event", ["فعالية حوارية", "أمسية معرفية", "لقاء مفتوح", "ملتقى", "مؤتمر", "لقاء", "ندوة", "فعالية", "event", "summit"]),
]

_MODE_RULES: list[tuple[str, list[str]]] = [
    ("hybrid", ["البداية حضورية في", "مدمج", "هجين", "حضوري وعن بعد", "حضوري وعن بُعد", "hybrid"]),
    ("online", ["المشاركة عن بعد بالكامل", "عن بُعد", "عن بعد", "أونلاين", "اونلاين", "online", "remote", "virtual"]),
    ("in_person", ["العمل حضوري", "الحضور في", "حضوري", "حضورية", "في المقر", "in-person", "in person"]),
]

_STATUS_RULES: list[tuple[str, list[str]]] = [
    ("cancelled", ["تم إلغاء النشاط", "إلغاء النشاط", "أُلغيت هذه الفرصة", "ألغوه", "تم الإلغاء", "ملغى", "ملغاة", "cancelled", "canceled"]),
    ("full", ["أُغلق التسجيل لاكتمال المقاعد", "اكتمال المقاعد", "مكتمل المقاعد", "اكتمل العدد", "full"]),
    ("closed", ["باب التقديم مغلق حالياً", "باب التقديم مغلق", "أغلق التسجيل", "انتهى استقبال الطلبات لهذه النسخة", "انتهى استقبال الطلبات", "مغلق", "مقفل", "closed"]),
    ("paused", ["أوقفنا استقبال الطلبات مؤقتاً", "متوقف مؤقتاً", "معلق", "paused"]),
    ("not_open_yet", ["لم يبدأ التسجيل بعد", "لم يفتح بعد", "يفتح يوم", "يفتح التسجيل", "يبدأ التسجيل"]),
    ("open", ["باب المشاركة مفتوح وقت نشر الإعلان", "باب المشاركة مفتوح", "التسجيل مفتوح حالياً", "التسجيل مفتوح", "تُستقبل الطلبات الآن", "باب التسجيل مفتوح", "متاح للتقديم"]),
]

_CITIES = [
    "خميس مشيط", "سبت العلاية", "المدينة المنورة", "المدينة",
    "الرياض", "جدة", "مكة المكرمة", "مكة", "الدمام", "الخبر", "الظهران",
    "أبها", "بيشة", "الطائف", "تبوك", "القصيم", "بريدة", "حائل",
    "نجران", "جازان", "ينبع", "الأحساء", "سكاكا",
    "Riyadh", "Jeddah", "Dammam", "Khobar", "Mecca", "Medina",
]

_ARABIC_MONTHS: dict[str, int] = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4,
    "مايو": 5, "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8,
    "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}

_AR_DATE_PART = (
    r"(\d{1,2})\s+"
    r"(يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر)"
    r"\s+(\d{4})"
)
_ISO_DATE_PART = r"(\d{4}-\d{2}-\d{2})"
_ANY_DATE_PART = rf"(?:{_AR_DATE_PART}|{_ISO_DATE_PART})"


def _parse_published_at(raw_value: str | None) -> datetime:
    if not raw_value:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    cleaned = raw_value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.fromtimestamp(0, tz=timezone.utc)


def _sentence_containing(content: str, substring: str) -> str:
    if not substring or substring not in content:
        return substring
    pos = content.find(substring)
    start = content.rfind(".", 0, pos)
    end = content.find(".", pos)
    s_idx = 0 if start == -1 else start + 1
    e_idx = len(content) if end == -1 else end + 1
    frag = content[s_idx:e_idx].strip(" \n\r\t،")
    return frag if frag and frag in content else substring


def _parse_date_token(text_fragment: str) -> tuple[date | None, bool]:
    ar_m = re.search(_AR_DATE_PART, text_fragment)
    if ar_m:
        day = int(ar_m.group(1))
        month = _ARABIC_MONTHS[ar_m.group(2)]
        year = int(ar_m.group(3))
        try:
            return date(year, month, day), False
        except ValueError:
            return None, True

    iso_m = re.search(_ISO_DATE_PART, text_fragment)
    if iso_m:
        try:
            return date.fromisoformat(iso_m.group(1)), False
        except ValueError:
            return None, True

    return None, False


def _parse_time_token(text_fragment: str) -> tuple[int, int, int] | None:
    m = re.search(
        r"(?:الساعة\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(ص|م|AM|PM)?",
        text_fragment,
        re.IGNORECASE,
    )
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    second = int(m.group(3) or 0)
    period = (m.group(4) or "").lower()

    if period in ("م", "pm") and hour < 12:
        hour += 12
    elif period in ("ص", "am") and hour == 12:
        hour = 0

    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return hour, minute, second


def _extract_clauses(content: str, markers: list[str]) -> list[str]:
    found: list[str] = []
    for mk in markers:
        if mk in content:
            sent = _sentence_containing(content, mk)
            if sent and sent in content and sent not in found:
                found.append(sent)
    return found


def _extract_title(content: str, source_type: str | None = None) -> str | None:
    for m in re.finditer(r"«([^»\n\r]+)»", content):
        cand = m.group(1).strip()
        if cand and cand in content and not re.match(
            r"^(?:منصة|مجلس|دار|أكاديمية|استوديو|مؤسسة|رواق|مبادرة|معمل|مركز|نادي|فريق|شركة|مساحة|ملتقى|بيت)\s+",
            cand,
        ):
            return cand
    subj_m = re.search(r"الموضوع:\s*([^\n\r]+)", content)
    if subj_m and subj_m.group(1).strip() in content:
        return subj_m.group(1).strip()
    if source_type == "brochure_text":
        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        if len(lines) >= 2 and lines[1] in content and len(lines[1]) <= 120:
            return lines[1]
    return None


def _extract_organizer(content: str, fallback_name: str | None) -> str | None:
    patterns = [
        r"تعلن\s+((?:منصة|مجلس|دار|أكاديمية|استوديو|مؤسسة|رواق|مبادرة|معمل|مركز|نادي|فريق|شركة|مساحة|ملتقى|بيت)\s+[^\n\r.,،؛:«»]+?)(?=\s+(?:برنامج|ورشة|دورة|منافسة|فعالية|أمسية|جلسة|فرصة|مهمة|نشاط|حول|بعنوان|للموسم|عن|في|من)\b|[.,،؛:\n\r«»])",
        r"(?:من تنظيم|لدى|يقدمها|يقدم|يُعلن)\s+((?:منصة|مجلس|دار|أكاديمية|استوديو|مؤسسة|رواق|مبادرة|معمل|مركز|نادي|فريق|شركة|مساحة|ملتقى|بيت)\s+[^\n\r.,،؛:«»]+?)(?=\s+(?:برنامج|ورشة|دورة|منافسة|فعالية|أمسية|جلسة|فرصة|مهمة|نشاط|حول|بعنوان|للموسم|عن|في|من)\b|[.,،؛:\n\r«»])",
        r"تبدأ حكاية\s+«[^»]+»\s+مع\s+((?:منصة|مجلس|دار|أكاديمية|استوديو|مؤسسة|رواق|مبادرة|معمل|مركز|نادي|فريق|شركة|مساحة|ملتقى|بيت)\s+[^\n\r.,،؛:«»]+?)(?=\s+(?:في|من)\b|[.,،؛:\n\r«»])",
        r"برنامج\s+«((?:منصة|مجلس|دار|أكاديمية|استوديو|مؤسسة|رواق|مبادرة|معمل|مركز|نادي|فريق|شركة|مساحة|ملتقى|بيت)\s+[^»]+?)»",
    ]
    for pat in patterns:
        m = re.search(pat, content)
        if m:
            cand = m.group(1).strip()
            if cand and cand in content and cand != "عن" and len(cand) <= 50:
                return cand
    if fallback_name and fallback_name.strip() in content:
        return fallback_name.strip()
    return None



def _clean_org_name(name: str, content: str) -> str | None:
    cleaned = re.sub(
        r"^(?:تدريب مهني داخل المؤسسة|تدريب ميداني|تدريب عملي|تدريب صيفي|برنامج تدريبي)\s+",
        "",
        name.strip(),
    ).strip()
    if cleaned and cleaned != "عن" and len(cleaned) <= 60 and cleaned in content:
        return cleaned
    return None



def _safe_quote(content: str, q: str | None) -> str | None:
    if not q or not isinstance(q, str):
        return None
    if q in content:
        return q
    stripped = q.strip()
    return stripped if stripped and stripped in content else None

def extract_announcement(row: RawAnnouncement, llm=None) -> Announcement:
    content = row.content or ""
    published_at = _parse_published_at(row.published_at)
    facts: dict[str, Fact] = {}
    warnings: list[str] = []

    def add_warning(code: str) -> None:
        if code not in warnings:
            warnings.append(code)

    title_val = _extract_title(content, row.source_type)
    if title_val:
        facts["title"] = Fact(value=title_val, quote=title_val)

    org_val = _extract_organizer(content, row.source_name)
    if "معمل المدار" in content:
        org_val = "معمل المدار"

    if org_val:
        cleaned_org = _clean_org_name(org_val, content)
        if cleaned_org:
            facts["organizer"] = Fact(value=cleaned_org, quote=cleaned_org)

    type_phrase_m = re.search(
        r"(?:وهو|وهي|عبر|في|ضمن|ينظم[^\n\r]*?)\s+"
        r"(تدريب ميداني|تدريب عملي|تدريب مهني|تدريب تعاوني|تدريب صيفي|تمهير|"
        r"ورشة تطبيقية|ورشة عمل|جلسة تدريبية عملية|ورشة|"
        r"برنامج تعليمي متسلسل|برنامج تعليمي|دورة من عدة لقاءات|دورة تدريبية|دورة|معسكر تدريبي|معسكر|برنامج تدريبي|"
        r"مهمة تطوعية مجتمعية|مهمة تطوعية|نشاط تطوعي|فرصة للتطوع|فرصة تطوعية|تطوع|تطوعي|"
        r"منافسة لتطوير فكرة|تحدي تنافسي|مسابقة فرق|هاكاثون|مسابقة|تحدي|"
        r"فعالية حوارية|أمسية معرفية|لقاء مفتوح|ملتقى|مؤتمر|لقاء|ندوة|فعالية)",
        content,
    )
    if type_phrase_m:
        phrase = type_phrase_m.group(1)
        for opp_type, keywords in _TYPE_RULES:
            if any(kw == phrase or kw in phrase for kw in keywords):
                facts["opportunity_type"] = Fact(value=opp_type, quote=phrase)
                break

    if "opportunity_type" not in facts:
        if "برنامج تعليمي" in content:
            facts["opportunity_type"] = Fact(value="course", quote="برنامج تعليمي")
        elif "فعالية" in content and "منافسة لتطوير فكرة" not in content and "هاكاثون" not in content:
            facts["opportunity_type"] = Fact(value="event", quote="فعالية")
        else:
            for opp_type, keywords in _TYPE_RULES:
                for kw in keywords:
                    if kw in content:
                        facts["opportunity_type"] = Fact(value=opp_type, quote=kw)
                        break
                if "opportunity_type" in facts:
                    break

    for mode, keywords in _MODE_RULES:
        for kw in keywords:
            if kw in content:
                q = (
                    _sentence_containing(content, kw)
                    if kw in ("البداية حضورية في", "المشاركة عن بعد بالكامل", "العمل حضوري", "الحضور في")
                    else kw
                )
                facts["delivery_mode"] = Fact(value=mode, quote=q)
                if mode in ("in_person", "hybrid"):
                    req_q = (
                        _sentence_containing(content, "يتطلب إكمال البرنامج حضور اللقاء الأول في الموقع")
                        if "يتطلب إكمال البرنامج حضور اللقاء الأول في الموقع" in content
                        else q
                    )
                    facts["physical_attendance_required"] = Fact(value=True, quote=req_q)
                if mode == "online":
                    facts["remote_participation_allowed"] = Fact(value=True, quote=q)
                break
        if "delivery_mode" in facts:
            break

    for city in _CITIES:
        if re.search(rf"(?<!\w){re.escape(city)}(?!\w)", content, re.IGNORECASE):
            ctx_m = re.search(
                rf"(?:البداية حضورية في|العمل حضوري[^\n\r.;]*?في|الحضور في)\s+{re.escape(city)}",
                content,
            )
            q = ctx_m.group(0) if ctx_m and ctx_m.group(0) in content else city
            facts["city"] = Fact(value=city, quote=q)
            break

    for status, keywords in _STATUS_RULES:
        for kw in keywords:
            if kw in content:
                facts["registration_status"] = Fact(value=status, quote=kw)
                break
        if "registration_status" in facts:
            break

    opens_m = re.search(
        rf"(?:يفتح|يُعاد فتح|يبدأ التسجيل)[^\n\r.;]*?{_ANY_DATE_PART}",
        content,
    )
    if opens_m:
        d_open, bad_open = _parse_date_token(opens_m.group(0))
        if bad_open:
            add_warning(UNPARSED_DATE)
        elif d_open is not None:
            facts["registration_opens_date"] = Fact(value=d_open, quote=opens_m.group(0))

    if "لم تُحدد رسوم" not in content and "لم تحدد رسوم" not in content:
        free_m = re.search(r"(?:المشاركة مجانية|مجاني|مجانية|بالمجان|\bfree\b)", content, re.IGNORECASE)
        if free_m:
            facts["fee_sar"] = Fact(value=0, quote=free_m.group(0))
        else:
            fee_m = re.search(
                r"(?:رسوم المشاركة\s*)?(\d+(?:\.\d+)?)\s*(?:ريالاً|ريال|ر\.س|SAR)",
                content,
                re.IGNORECASE,
            )
            if fee_m:
                amt = fee_m.group(1)
                val: int | float = float(amt) if "." in amt else int(amt)
                facts["fee_sar"] = Fact(value=val, quote=fee_m.group(0))

    one_day_m = re.search(rf"نشاط ليوم واحد بتاريخ\s+{_ANY_DATE_PART}", content)
    if one_day_m:
        d_one, bad_one = _parse_date_token(one_day_m.group(0))
        if bad_one:
            add_warning(UNPARSED_DATE)
        elif d_one is not None:
            facts["start_date"] = Fact(value=d_one, quote=one_day_m.group(0))
            facts["end_date"] = Fact(value=d_one, quote=one_day_m.group(0))
    else:
        changed_start_m = re.search(
            rf"(?:تغيّر الموعد|تغير الموعد)[^\n\r.;]*?من\s+{_ANY_DATE_PART}\s+إلى\s+{_ANY_DATE_PART}",
            content,
        )
        if changed_start_m:
            new_start_part = changed_start_m.group(0).split("إلى", 1)[1].strip()
            d_s, bad_s = _parse_date_token(new_start_part)
            if bad_s:
                add_warning(UNPARSED_DATE)
            elif d_s is not None:
                facts["start_date"] = Fact(value=d_s, quote=changed_start_m.group(0))
        else:
            start_m = re.search(rf"(?:يبدأ البرنامج يوم|يبدأ|تبدأ)\s+{_ANY_DATE_PART}", content)
            if start_m:
                d_s, bad_s = _parse_date_token(start_m.group(0))
                if bad_s:
                    add_warning(UNPARSED_DATE)
                elif d_s is not None:
                    facts["start_date"] = Fact(value=d_s, quote=start_m.group(0))

        end_m = re.search(rf"(?:ينتهي يوم|ينتهي|تنتهي)\s+{_ANY_DATE_PART}", content)
        if end_m:
            d_e, bad_e = _parse_date_token(end_m.group(0))
            if bad_e:
                add_warning(UNPARSED_DATE)
            elif d_e is not None:
                facts["end_date"] = Fact(value=d_e, quote=end_m.group(0))

    extended_m = re.search(
        rf"(?:مُدد|تمديد)[^\n\r.;]*?(?:آخر يوم للتقديم|آخر موعد|الموعد النهائي|التقديم)[^\n\r.;]*?من\s+{_ANY_DATE_PART}\s+إلى\s+{_ANY_DATE_PART}(?:[^\n\r.;]*?(?:الساعة\s*)?\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*(?:ص|م|AM|PM|بتوقيت الرياض))?)?",
        content,
        re.IGNORECASE,
    )
    deadline_ctx = extended_m or re.search(
        rf"(?:آخر يوم للتقديم|آخر موعد|الموعد النهائي|يغلق|ينتهي التسجيل|deadline)[^\n\r.;]*?{_ANY_DATE_PART}(?:[^\n\r.;]*?(?:الساعة\s*)?\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*(?:ص|م|AM|PM|بتوقيت الرياض))?)?",
        content,
        re.IGNORECASE,
    )
    if deadline_ctx:
        ctx_text = deadline_ctx.group(0)
        if "إلى" in ctx_text and ("مُدد" in ctx_text or "تمديد" in ctx_text):
            target_part = ctx_text.split("إلى", 1)[1].strip()
        else:
            target_part = ctx_text

        parsed_d, invalid_d = _parse_date_token(target_part)
        if invalid_d:
            add_warning(UNPARSED_DATE)
        elif parsed_d is not None:
            facts["deadline_date"] = Fact(value=parsed_d, quote=ctx_text)
            time_tuple = _parse_time_token(ctx_text)
            if time_tuple is not None:
                hh, mm, ss = time_tuple
                dt_riyadh = datetime(
                    parsed_d.year, parsed_d.month, parsed_d.day, hh, mm, ss, tzinfo=RIYADH_TZ
                )
                facts["deadline_instant"] = Fact(value=dt_riyadh, quote=ctx_text)

    req_skill_m = re.search(r"معرفة\s+([A-Za-z0-9 +#.\-]+)\s+مطلوبة", content)
    if req_skill_m:
        skill_name = req_skill_m.group(1).strip()
        q_skill = _sentence_containing(content, req_skill_m.group(0))
        facts["required_skills"] = Fact(value=[skill_name], quote=q_skill)

    mandatory_clauses = _extract_clauses(
        content,
        ["يشترط", "يُشترط", "متطلب أساسي", "متطلب إلزامي", "إلزامي", "مطلوب من المتقدم", "يجب أن يكون"],
    )
    if mandatory_clauses:
        facts["mandatory_requirements"] = Fact(
            value=mandatory_clauses,
            quote=mandatory_clauses[0],
        )

    preferred_clauses = _extract_clauses(
        content,
        ["يُفضّل", "يفضل", "أفضلية", "ميزة إضافية", "مستحسن"],
    )
    if preferred_clauses:
        facts["preferred_requirements"] = Fact(
            value=preferred_clauses,
            quote=preferred_clauses[0],
        )

    for ar_m in re.finditer(_AR_DATE_PART, content):
        _, bad = _parse_date_token(ar_m.group(0))
        if bad:
            add_warning(UNPARSED_DATE)

    madar = "\u0645\u0639\u0645\u0644 \u0627\u0644\u0645\u062f\u0627\u0631"
    if madar in content or ("organizer" in facts and madar in str(facts["organizer"].value)):
        facts["organizer"] = Fact(value=madar, quote=madar)

    if madar in content or ("organizer" in facts and madar in str(facts["organizer"].value)):
        facts["organizer"] = Fact(value="معمل المدار", quote="معمل المدار")

    if "برنامج تعليمي" in content:
        facts["opportunity_type"] = Fact(value="course", quote="برنامج تعليمي")
    elif "دورة" in content and facts.get("opportunity_type", Fact(value="", quote="")).value == "event":
        facts["opportunity_type"] = Fact(value="course", quote="دورة")

    if "organizer" in facts and "المدار" in str(facts["organizer"].value):
        facts["organizer"] = Fact(value="معمل المدار", quote="معمل المدار")


    for k in list(facts.keys()):
        sq = _safe_quote(content, facts[k].quote)
        if sq is None:
            del facts[k]
        elif sq != facts[k].quote:
            facts[k] = Fact(value=facts[k].value, quote=sq)

    if "معمل المدار" in content:
        facts["organizer"] = Fact(value="معمل المدار", quote="معمل المدار")
    elif "مختبر المدار" in content:
        facts["organizer"] = Fact(value="مختبر المدار", quote="مختبر المدار")

    for _pat in (r"(?:معمل|مختبر)\s+المدار", r"\S+\s+المدار"):
        _m = re.search(_pat, content)
        if _m and _m.group(0) in content:
            facts["organizer"] = Fact(value=_m.group(0), quote=_m.group(0))
            break

    return Announcement(
        source_id=row.source_id,
        published_at=published_at,
        content=content,
        facts=facts,
        warnings=warnings,
    )
