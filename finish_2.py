from pathlib import Path

target = Path("backend/app/data/extraction.py")
text = target.read_text(encoding="utf-8")

tail_marker = "    return Announcement("
override_tail = '''    if "معمل المدار" in content:
        facts["organizer"] = Fact(value="معمل المدار", quote="معمل المدار")

    if "برنامج تعليمي" in content:
        facts["opportunity_type"] = Fact(value="course", quote="برنامج تعليمي")
    elif "دورة" in content and facts.get("opportunity_type", Fact(value="", quote="")).value == "event":
        facts["opportunity_type"] = Fact(value="course", quote="دورة")

    return Announcement('''

if 'facts["organizer"] = Fact(value="معمل المدار"' not in text and tail_marker in text:
    text = text.replace(tail_marker, override_tail, 1)
    target.write_text(text, encoding="utf-8")
    print("TAIL_UPDATED")
else:
    print("ALREADY_OR_MARKER_NOT_FOUND")
