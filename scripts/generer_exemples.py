"""Crée 5 dossiers d'appels d'offres FICTIFS pour tester Safqa.

Pourquoi des faux dossiers ? Parce qu'on connaît la « bonne réponse » de chaque champ
(caution, date, montant…). On peut donc NOTER l'extraction et la recherche avec des
chiffres. Les organismes sont inventés et chaque page porte la mention « DOCUMENT FICTIF ».

Les 5 dossiers couvrent les cas difficiles du monde réel :
  1. PDF français avec texte et tableau (bordereau des prix)
  2. PDF français SCANNÉ (image seulement → il faut l'OCR)
  3. PDF en arabe
  4. PDF bilingue français + arabe, avec un tableau des lots
  5. PDF arabe SCANNÉ

Usage : python scripts/generer_exemples.py   (il faut LibreOffice : commande `soffice`)
Sortie : data/exemples/*.pdf et eval/verite_extraction.json
"""

import json
import random
import subprocess
import tempfile
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "data" / "exemples"
FICTIF_FR = "DOCUMENT FICTIF — EXEMPLE CRÉÉ POUR TESTER SAFQA"
FICTIF_AR = "وثيقة وهمية — مثال أنشئ لاختبار صفقة"

STYLE = """
<style>
 body { font-family: 'DejaVu Sans'; font-size: 11pt; line-height: 1.45; }
 .fictif { color: #b00; font-size: 9pt; text-align: center; border: 1px solid #b00; padding: 3px; }
 h1 { font-size: 14pt; text-align: center; } h2 { font-size: 12pt; margin-top: 14pt; }
 table { border-collapse: collapse; width: 100%; font-size: 9.5pt; }
 td, th { border: 1px solid #000; padding: 4px; }
 .saut { page-break-before: always; }
</style>
"""


def html_fr(contenu: str) -> str:
    return (
        f'<html lang="fr"><head><meta charset="utf-8">{STYLE}</head><body>'
        f'<p class="fictif">{FICTIF_FR}</p>{contenu}</body></html>'
    )


def html_ar(contenu: str) -> str:
    return (
        f'<html lang="ar" dir="rtl"><head><meta charset="utf-8">{STYLE}</head>'
        f'<body dir="rtl"><p class="fictif">{FICTIF_AR}</p>{contenu}</body></html>'
    )


PIECES_FR = """
<p>Dossier administratif :</p>
<ul>
 <li>la déclaration sur l'honneur ;</li>
 <li>l'original du récépissé du cautionnement provisoire ;</li>
 <li>l'attestation de situation fiscale datant de moins d'un an ;</li>
 <li>l'attestation d'affiliation à la CNSS datant de moins d'un an ;</li>
 <li>le certificat d'immatriculation au registre de commerce.</li>
</ul>
"""

DOSSIER_1 = html_fr(f"""
<p>ROYAUME DU MAROC<br>AGENCE FICTIVE DE DÉVELOPPEMENT NUMÉRIQUE (AFDN)</p>
<h1>AVIS D'APPEL D'OFFRES OUVERT N° 01/2026/AFDN<br>Séance publique</h1>
<p>Le 22/12/2026 à 10 heures, il sera procédé, dans les bureaux de l'Agence Fictive de
Développement Numérique, sise au 12 avenue Exemple à Ville-Exemple, à l'ouverture des plis
relatifs à l'appel d'offres sur offres des prix pour : la conception, la réalisation et
l'hébergement du site web institutionnel de l'AFDN.</p>
<p>Le dossier d'appel d'offres peut être téléchargé à partir du portail des marchés publics.</p>
<p>Le cautionnement provisoire est fixé à : 15 000,00 dirhams (quinze mille dirhams).</p>
<p>L'estimation des coûts des prestations établie par le maître d'ouvrage est fixée à :
480 000,00 dirhams TTC.</p>
<p>Les concurrents doivent déposer leurs dossiers par voie électronique dans le portail des
marchés publics.</p>
<h1 class="saut">RÈGLEMENT DE CONSULTATION</h1>
<h2>Article 1 : Objet du règlement de consultation</h2>
<p>Le présent règlement concerne l'appel d'offres ouvert pour la conception, la réalisation
et l'hébergement du site web institutionnel de l'AFDN, en français et en arabe.</p>
<h2>Article 2 : Maître d'ouvrage</h2>
<p>Le maître d'ouvrage est l'Agence Fictive de Développement Numérique (AFDN), représentée
par son directeur général.</p>
<h2>Article 3 : Conditions requises des concurrents</h2>
<p>Seules peuvent participer les personnes physiques ou morales en situation fiscale
régulière et affiliées à la CNSS.</p>
<h2>Article 4 : Pièces justificatives à fournir</h2>
{PIECES_FR}
<p>Dossier technique : une note indiquant les moyens humains et techniques du concurrent et
les attestations de références de projets web similaires.</p>
<h2>Article 5 : Délai d'exécution</h2>
<p>Le délai d'exécution est fixé à quatre (4) mois à compter de l'ordre de service.</p>
<h2>Article 6 : Critères d'évaluation des offres</h2>
<p>L'offre technique est notée sur 60 points (méthodologie, équipe, références) et l'offre
financière sur 40 points.</p>
<h2 class="saut">Article 7 : Bordereau des prix – détail estimatif</h2>
<table border="1" cellspacing="0" cellpadding="4">
 <tr><th>N°</th><th>Désignation</th><th>Unité</th><th>Quantité</th><th>Prix unitaire HT (DH)</th><th>Prix total HT (DH)</th></tr>
 <tr><td>1</td><td>Conception graphique et maquettes</td><td>Forfait</td><td>1</td><td>60 000</td><td>60 000</td></tr>
 <tr><td>2</td><td>Développement du site en français et en arabe</td><td>Forfait</td><td>1</td><td>220 000</td><td>220 000</td></tr>
 <tr><td>3</td><td>Hébergement et maintenance</td><td>Mois</td><td>12</td><td>5 000</td><td>60 000</td></tr>
 <tr><td>4</td><td>Formation des administrateurs</td><td>Jour</td><td>10</td><td>6 000</td><td>60 000</td></tr>
 <tr><td colspan="5">Total HT</td><td>400 000</td></tr>
 <tr><td colspan="5">TVA 20 %</td><td>80 000</td></tr>
 <tr><td colspan="5">Total TTC</td><td>480 000</td></tr>
</table>
""")

DOSSIER_2 = html_fr(f"""
<p>ROYAUME DU MAROC<br>OFFICE FICTIF DE L'EAU DE VILLE-EXEMPLE (OFEVE)</p>
<h1>AVIS D'APPEL D'OFFRES OUVERT N° 02/2026/OFEVE<br>Séance publique</h1>
<p>Le 05/01/2027 à 11 heures, il sera procédé, dans les bureaux de l'Office Fictif de l'Eau
de Ville-Exemple, à l'ouverture des plis relatifs à l'appel d'offres sur offres des prix
pour : la maintenance préventive et corrective du parc informatique de l'Office
(300 postes de travail) pour une durée d'un an.</p>
<p>Le cautionnement provisoire est fixé à : 8 000,00 dirhams (huit mille dirhams).</p>
<p>L'estimation des coûts des prestations établie par le maître d'ouvrage est fixée à :
250 000,00 dirhams TTC.</p>
<p>Une visite des lieux est prévue le 18/12/2026 à 10 heures au siège de l'Office.</p>
<h2>Article 1 : Maître d'ouvrage</h2>
<p>Le maître d'ouvrage est l'Office Fictif de l'Eau de Ville-Exemple (OFEVE).</p>
<h2>Article 2 : Pièces justificatives à fournir</h2>
{PIECES_FR}
<h2>Article 3 : Délai d'exécution</h2>
<p>Le marché est conclu pour une durée de douze (12) mois.</p>
<h2>Article 4 : Critère de choix</h2>
<p>Le marché sera attribué au concurrent ayant présenté l'offre la plus avantageuse,
c'est-à-dire l'offre la moins-disante.</p>
""")

PIECES_AR = """
<ul>
 <li>التصريح بالشرف</li>
 <li>الوصل الأصلي للضمان المؤقت</li>
 <li>شهادة الوضعية الجبائية</li>
 <li>شهادة الانخراط في الصندوق الوطني للضمان الاجتماعي</li>
 <li>شهادة التقييد في السجل التجاري</li>
</ul>
"""

DOSSIER_3 = html_ar(f"""
<p>المملكة المغربية<br>جماعة المدينة النموذجية (جماعة وهمية)</p>
<h1>إعلان عن طلب عروض مفتوح رقم 03/2026/جمن<br>جلسة عمومية</h1>
<p>في يوم 12/01/2027 على الساعة العاشرة صباحا (10:00)، سيتم في مكتب رئيس جماعة المدينة
النموذجية فتح الأظرفة المتعلقة بطلب العروض المفتوح بعروض أثمان من أجل: أشغال تهيئة الساحة
العمومية وتجهيزها بالإنارة.</p>
<p>يمكن تحميل ملف طلب العروض من بوابة الصفقات العمومية.</p>
<p>حدد مبلغ الضمان المؤقت في: 50.000,00 درهم (خمسون ألف درهم).</p>
<p>حددت كلفة تقدير الأعمال من طرف صاحب المشروع في مبلغ: 2.400.000,00 درهم مع احتساب الرسوم.</p>
<p>يجب على المتنافسين إيداع ملفاتهم بطريقة إلكترونية في بوابة الصفقات العمومية.</p>
<h2>المادة 1: صاحب المشروع</h2>
<p>صاحب المشروع هو جماعة المدينة النموذجية، ممثلة في شخص رئيسها.</p>
<h2>المادة 2: الوثائق المثبتة</h2>
{PIECES_AR}
<p>شهادة التأهيل والتصنيف: القطاع أ، الدرجة 3.</p>
<h2>المادة 3: أجل التنفيذ</h2>
<p>حدد أجل التنفيذ في ستة (6) أشهر ابتداء من تاريخ الأمر بالشروع في الأشغال.</p>
<h2>المادة 4: زيارة الأماكن</h2>
<p>ستنظم زيارة للأماكن يوم 28/12/2026 على الساعة العاشرة صباحا.</p>
""")

DOSSIER_4_FR = f"""
<p>ROYAUME DU MAROC<br>ÉTABLISSEMENT FICTIF DE FORMATION (EFF)</p>
<h1>AVIS D'APPEL D'OFFRES OUVERT N° 04/2026/EFF<br>Séance publique</h1>
<p>Le 15/01/2027 à 10 heures, il sera procédé, dans les bureaux de l'Établissement Fictif de
Formation, à l'ouverture des plis relatifs à l'appel d'offres sur offres des prix pour :
la fourniture de matériel informatique en deux lots.</p>
<p>Le cautionnement provisoire est fixé à : 10 000,00 dirhams.</p>
<p>L'estimation des coûts des prestations établie par le maître d'ouvrage est fixée à :
600 000,00 dirhams TTC.</p>
<h2>Article 1 : Allotissement</h2>
<table border="1" cellspacing="0" cellpadding="4">
 <tr><th>Lot</th><th>Désignation</th><th>Quantité</th></tr>
 <tr><td>1</td><td>Ordinateurs portables</td><td>80</td></tr>
 <tr><td>2</td><td>Imprimantes réseau</td><td>15</td></tr>
</table>
<h2>Article 2 : Pièces justificatives à fournir</h2>
{PIECES_FR}
"""

DOSSIER_4_AR = """
<p class="saut">المملكة المغربية<br>مؤسسة التكوين الوهمية</p>
<h1>إعلان عن طلب عروض مفتوح رقم 04/2026</h1>
<p>في يوم 15/01/2027 على الساعة العاشرة (10:00)، سيتم فتح الأظرفة المتعلقة بطلب العروض من
أجل: توريد معدات معلوماتية في حصتين.</p>
<p>حدد مبلغ الضمان المؤقت في: 10.000,00 درهم.</p>
<p>حددت كلفة تقدير الأعمال من طرف صاحب المشروع في مبلغ: 600.000,00 درهم مع احتساب الرسوم.</p>
"""

DOSSIER_4 = (
    f'<html lang="fr"><head><meta charset="utf-8">{STYLE}</head><body>'
    f'<p class="fictif">{FICTIF_FR}</p>{DOSSIER_4_FR}'
    f'<div dir="rtl" lang="ar"><p class="fictif">{FICTIF_AR}</p>{DOSSIER_4_AR}</div></body></html>'
)

DOSSIER_5 = html_ar(f"""
<p>المملكة المغربية<br>المكتب الوهمي للنقل الحضري</p>
<h1>إعلان عن طلب عروض مفتوح رقم 05/2026/مون</h1>
<p>في يوم 20/01/2027 على الساعة الحادية عشرة (11:00)، سيتم في مقر المكتب الوهمي للنقل الحضري
فتح الأظرفة المتعلقة بطلب العروض المفتوح من أجل: خدمات تنظيف المقرات الإدارية.</p>
<p>حدد مبلغ الضمان المؤقت في: 12.000,00 درهم.</p>
<p>حددت كلفة تقدير الأعمال من طرف صاحب المشروع في مبلغ: 360.000,00 درهم مع احتساب الرسوم.</p>
<h2>المادة 1: الوثائق المثبتة</h2>
{PIECES_AR}
<h2>المادة 2: أجل التنفيذ</h2>
<p>حدد أجل التنفيذ في اثني عشر (12) شهرا.</p>
""")

# La « vérité » : ce que l'extraction doit retrouver dans chaque fichier.
# (l'évaluation compare toujours des textes normalisés : accents et formes arabes ignorés)
PIECES_CLES_FR = ["honneur", "cautionnement provisoire", "fiscale", "cnss", "registre de commerce"]
# (« للضمان » = « ل » + « الضمان » : on cherche donc « ضمان المؤقت », sans l'article)
PIECES_CLES_AR = ["بالشرف", "ضمان المؤقت", "الجبائية", "ضمان الاجتماعي", "السجل التجاري"]

DOSSIERS = [
    {
        "fichier": "AO_01-2026_site-web_FR.pdf",
        "html": DOSSIER_1,
        "scan": False,
        "verite": {
            "numero_ao": "01/2026/AFDN",
            "date_limite": "2026-12-22T10:00",
            "caution_provisoire_mad": 15000.0,
            "estimation_mad": 480000.0,
            "maitre_ouvrage_contient": "agence fictive de developpement numerique",
            "objet_contient": "site web",
            "pieces_contiennent": PIECES_CLES_FR,
        },
    },
    {
        "fichier": "AO_02-2026_maintenance-informatique_SCAN.pdf",
        "html": DOSSIER_2,
        "scan": True,
        "verite": {
            "numero_ao": "02/2026/OFEVE",
            "date_limite": "2027-01-05T11:00",
            "caution_provisoire_mad": 8000.0,
            "estimation_mad": 250000.0,
            "maitre_ouvrage_contient": "office fictif de l'eau",
            "objet_contient": "maintenance",
            "pieces_contiennent": PIECES_CLES_FR,
        },
    },
    {
        "fichier": "AO_03-2026_amenagement_AR.pdf",
        "html": DOSSIER_3,
        "scan": False,
        "verite": {
            "numero_ao": "03/2026/جمن",
            "date_limite": "2027-01-12T10:00",
            "caution_provisoire_mad": 50000.0,
            "estimation_mad": 2400000.0,
            "maitre_ouvrage_contient": "جماعة المدينة النموذجية",
            "objet_contient": "تهيئة",
            "pieces_contiennent": PIECES_CLES_AR,
        },
    },
    {
        "fichier": "AO_04-2026_fournitures-informatiques_FR-AR.pdf",
        "html": DOSSIER_4,
        "scan": False,
        "verite": {
            "numero_ao": "04/2026/EFF",
            "date_limite": "2027-01-15T10:00",
            "caution_provisoire_mad": 10000.0,
            "estimation_mad": 600000.0,
            "maitre_ouvrage_contient": "etablissement fictif de formation",
            "objet_contient": "materiel informatique",
            "pieces_contiennent": PIECES_CLES_FR,
        },
    },
    {
        "fichier": "AO_05-2026_nettoyage_AR_SCAN.pdf",
        "html": DOSSIER_5,
        "scan": True,
        "verite": {
            "numero_ao": "05/2026/مون",
            "date_limite": "2027-01-20T11:00",
            "caution_provisoire_mad": 12000.0,
            "estimation_mad": 360000.0,
            "maitre_ouvrage_contient": "المكتب الوهمي للنقل الحضري",
            "objet_contient": "تنظيف",
            "pieces_contiennent": PIECES_CLES_AR,
        },
    },
]


def html_vers_pdf(html: str, nom: str, dossier_tmp: Path) -> Path:
    """Convertit le HTML en PDF avec LibreOffice (comme un document Word exporté)."""
    source = dossier_tmp / f"{Path(nom).stem}.html"
    source.write_text(html, encoding="utf-8")
    subprocess.run(
        [
            "soffice",
            "--headless",
            "--convert-to",
            "pdf:writer_web_pdf_Export",
            "--outdir",
            str(dossier_tmp),
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    return dossier_tmp / f"{Path(nom).stem}.pdf"


def simuler_scan(pdf: Path, sortie: Path, graine: int) -> None:
    """Transforme un PDF en « scan » : chaque page devient une image un peu penchée et bruitée."""
    rng = random.Random(graine)
    images = []
    for page in pymupdf.open(pdf):
        pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        img = img.rotate(rng.uniform(-0.8, 0.8), expand=False, fillcolor=255)
        img = img.filter(ImageFilter.GaussianBlur(0.4))
        images.append(img.convert("RGB"))
    images[0].save(sortie, save_all=True, append_images=images[1:], resolution=200)


def main() -> None:
    SORTIE.mkdir(parents=True, exist_ok=True)
    verites = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for i, d in enumerate(DOSSIERS):
            pdf = html_vers_pdf(d["html"], d["fichier"], tmp)
            cible = SORTIE / d["fichier"]
            if d["scan"]:
                simuler_scan(pdf, cible, graine=i)
            else:
                cible.write_bytes(pdf.read_bytes())
            verites[d["fichier"]] = d["verite"]
            print("créé :", cible.relative_to(RACINE))
    chemin = RACINE / "eval" / "verite_extraction.json"
    chemin.parent.mkdir(exist_ok=True)
    chemin.write_text(json.dumps(verites, ensure_ascii=False, indent=2), encoding="utf-8")
    print("vérité :", chemin.relative_to(RACINE))


if __name__ == "__main__":
    main()
