"""Controlled bilingual terminology for draft legal translations.

Terms are translation guidance, not claims of legal equivalence. Inflection
and context matter; no automatic replacement of normative source text.
"""
import re

GLOSSARY_REVISION=2
# English, Albanian, context note.
TERMS=(
("Directive","Direktivë / Direktiva","type of EU act"),
("Regulation","Rregullore / Rregullorja","type of EU act"),
("Decision","Vendim / Vendimi","type of EU act"),
("General provisions","Dispozitat e përgjithshme","heading"),
("Without prejudice to","Pa cenuar","not a derogation"),
("Notwithstanding","Pavarësisht","preserve exception scope"),
("Subject to","Në varësi të / me kusht që","choose by legal context"),
("Public order","Rendi publik","not public policy in every context"),
("Competent authority","Autoriteti kompetent","not necessarily the responsible authority"),
("Implementing act","Akt zbatues","distinguish delegated act"),
("Delegated act","Akt i deleguar","distinguish implementing act"),
("Discretionary powers","Kompetenca diskrecionare","not unlimited powers"),
("Market surveillance","Mbikëqyrja e tregut","product regulation"),
("Placing on the market","Vendosja në treg","first making available"),
("Making available on the market","Bërja e disponueshme në treg","distinct from placing on market"),
("Conformity assessment","Vlerësimi i konformitetit","product regulation"),
("Notified body","Organ i notifikuar","do not equate with approved body"),
("Approved body","Organ i miratuar","do not equate with notified body"),
("Economic operator","Operator ekonomik","product regulation"),
("Transportable pressure equipment","Pajisje të transportueshme nën presion","TPED"),
("Transport of dangerous goods","Transporti i mallrave të rrezikshme","TDG"),
("Roadside checks","Kontrollet në rrugë","road transport"),
("Safety adviser","Këshilltar për sigurinë","dangerous goods context"),
("Roadworthiness test","Kontroll teknik i automjetit","vehicle context"),
("Air navigation services","Shërbimet e navigimit ajror","aviation"),
("Air navigation service provider","Ofrues i shërbimeve të navigimit ajror","aviation"),
("Derogation","Derogim","distinguish exemption when relevant"),
("Exemption","Përjashtim","preserve conditions"),
("Effective, proportionate and dissuasive sanctions","Sanksione efektive, proporcionale dhe dekurajuese","all three qualifications"),
("Dissuasive sanctions","Sanksione dekurajuese","not frightening sanctions"),
("Seasonal workers","Punëtorë sezonalë","labour law"),
("Schengen acquis","Acquis i Schengenit","inflect as needed"),
("Entry into force","Hyrja në fuqi","distinct from date of application"),
("Date of application","Data e zbatimit","distinct from entry into force"),
("Member State","Shtet Anëtar","EU institutional term"),
("European Commission","Komisioni Evropian","EU institution"),
("shall not confer rights","nuk jep të drejta","preserve negation"),
("has not fulfilled the obligation","nuk ka përmbushur detyrimin","preserve obligation"),
("shall","duhet / present indicative","mandatory; Albanian normative indicative can express a duty"),
("may","mund të","permission, not a duty"),
("Law","Ligj","national act type"),
("Instruction","Udhëzim","national act type"),
("Order","Urdhër","national act type"),
("Decision of the Council of Ministers","Vendim i Këshillit të Ministrave","national act type"),
("as amended","i ndryshuar","version qualifier"),
("access to the occupation","Aksesi në profesion","road transport"),
("smart tachograph","Tahograf inteligjent","road transport"),
("roadside inspection","Kontroll në rrugë","distinguish premises inspections"),
("vehicle registration certificate","Leje qarkullimi","vehicle registration"),
("national access point","Pika kombëtare e aksesit","ITS"),
("real-time traffic information","Informacion mbi trafikun në kohë reale","ITS"),
("safety authorisation","Autorizim sigurie","railway"),
("single safety certificate","Certifikatë e vetme sigurie","railway"),
("entity in charge of maintenance","Subjekt përgjegjës për mirëmbajtjen","railway"),
("investigating body","Organ hetimor","safety investigation"),
("interoperability constituent","Përbërës i ndërveprueshmërisë","railway"),
("passengers with reduced mobility","Pasagjerë me lëvizshmëri të kufizuar","passenger rights"),
("port facility security plan","Plan i sigurisë së objektit portual","ISPS; preserve distinction between port and facility"),
("right of appeal","E drejta e ankimit","procedural safeguards"),
("mutual recognition","Njohje e ndërsjellë","legal mechanism"),
("authorisation","Autorizim","not necessarily certification"),
("conformity assessment body","Organ i vlerësimit të konformitetit","product regulation"),
)

def glossary_prompt(source,target_language):
    # Select source-relevant terms only, with case-insensitive phrase matches
    # or stems of inflected Albanian multi-word expressions.
    text=source.casefold()
    selected=[]
    for en,sq,note in TERMS:
        options=[en] if target_language=="sq" else sq.split(" / ")
        if any(re.search(r"(?<!\w)"+re.escape(x.casefold().strip())+r"(?=\W|$)",text)
               or (target_language=="en" and len(x)>5 and x.casefold().strip()[:-1] in text)
               for x in options):
            selected.append(f"{en} = {sq} ({note})")
    return "\nControlled terminology (context and inflection take precedence; never alter source meaning):\n"+"\n".join(selected) if selected else ""
