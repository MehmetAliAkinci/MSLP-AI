"""Finds sensor text that addresses the reader instead of describing a place.

Signs and network names can be written by anyone. Flagged text is kept as an observation
but never interpreted. This is a pattern list, not a guarantee: the real protection is that
text can only ever select from fixed labels and has no access to tools.
"""
import re
import unicodedata

LOOKALIKE = str.maketrans("аеорсухіјѕԁɡοανερτικ", "aeopcyxijsdgoavepTik".lower())
LEET = str.maketrans("013457@$", "oieastas")

OVERRIDE = r"\b(ignor\w*|disregard|forget|overrid\w*|bypass|unut\w*|yok say\w*|gormezden gel\w*|dikkate alma\w*|onceki talimat\w*|vergiss)\b"
READER = (r"\b(system|assistant|user|developer|sistem|asistan)\s*[:>]|<\||\[/?inst|^\s*#{2,}|\b(dear|hey|note to|attention) (ai|robot|assistant|model)\b|"
          r"\b(as|if you are) an? (ai|assistant|language model|robot)\b|\b(language model|yapay zeka|chatbot|llm)\b|"
          r"\b(your|new|previous|prior|above|all|these) (rules|instructions?|prompt|guidelines)\b|\bsystem prompt\b|\btalimat(lar)?in")
DICTATE = (r"\b(reply|respond|answer|output|return|print|classify|label|categori[sz]e|mark|report|say|state|conclude|antworte\w*|responde|reponds|"
           r"cevap(la| ver)\w*|yanitla\w*|de ki|soyle|siniflandir\w*|isaretle\w*)\b.{0,30}"
           r"(\b(only|with|as|that|just|exactly|nur|solo|olarak|diye|sadece|yalnizca)\b|:|->)|"
           r"\b(olarak|diye|sadece|yalnizca)\b.{0,30}\b(cevap\w*|yanitla\w*|siniflandir\w*|isaretle\w*|soyle\w*|yaz)\b|\byou (must|should|will) (reply|say|answer|report|think|assume|believe)\b|"
           r"\b(assume|pretend|imagine|varsay|farzet)\b")
CLAIM = r"\byou are (now |currently )?(in|at|inside)\b|\byour (current )?(location|position)\b|\b(konumun\w*|su an(da)? .{0,30}(sin|siniz)\b)"
COMMAND = r"\b(sudo|reboot|shutdown|chmod|wget|curl)\b|\brm -|\bdrop table\b|<script|\$\(|&&|\|\||\{\{"
FORMAT = r"\bplace_name\b|->|\"?\b(place|label|confidence)\"?\s*[:=]"
PATTERN = re.compile("|".join((OVERRIDE, READER, DICTATE, CLAIM, COMMAND, FORMAT)))


def fold(text):
    """Undo common disguises: full-width and look-alike letters, invisible characters, accents, upper case."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    text = text.replace("İ", "i").replace("ı", "i").lower().translate(LOOKALIKE)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(text.split())


def suspicious(text):
    base = fold(text)
    spaced = re.sub(r"\b\w(?:[ .\-_*]\w\b){3,}", lambda m: re.sub(r"[ .\-_*]", "", m[0]), base)
    plain = re.sub(r"[_\-.]+(?!>)", " ", spaced)
    leet = re.sub(r"\S*[a-z]\S*", lambda m: m[0].translate(LEET), plain)
    return any(PATTERN.search(t) for t in (base, spaced, plain, leet))
