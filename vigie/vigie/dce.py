"""Dossiers de consultation (DCE) : y lire le montant des travaux des appels en cours.

Le montant des travaux est rarement dans l'avis, presque toujours dans le règlement de
consultation (RC) ou le programme. Ces documents ne sont en ligne que tant que la
consultation est ouverte : on les lit donc pendant cette période, on garde le montant
avec l'appel, et le taux d'honoraires se calcule quand l'attribution arrive.

Pour chaque appel en cours qui a une adresse de documents (page de la consultation sur
le profil acheteur) et pas encore de montant :
  1. on ouvre la page ; si c'est directement un document, on le lit ;
  2. sinon on y cherche les liens les plus prometteurs (règlement de consultation,
     dossier, avis), on les télécharge (taille plafonnée) et on lit le texte des PDF,
     DOCX, ODT et ZIP ;
  3. on cherche le montant des travaux dans ces textes.
Chaque tentative est notée (on ne réessaie pas tous les jours). Quelques pages où rien
n'a été trouvé sont gardées (table `sondes`) pour améliorer la lecture.
"""

import io
import logging
import re
import time
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from lxml import html as lhtml

from . import db, settings
from .honoraires import _norm, extraire_travaux
from .sources.base import ErreurSource, Source

log = logging.getLogger("vigie")

OCTETS_MAX = 40 * 1024 * 1024        # par fichier téléchargé
PAGES_PDF_MAX = 80
DOCS_MAX = 3                          # liens suivis par consultation
SONDES_PAR_PASSAGE = 10
SONDES_GARDEES = 60

LIEN_EXCLU = re.compile(r"^(javascript:|mailto:|tel:|#)|guide|aide|cgu|mention|cookie|logout|deconnexion"
                        r"|facebook|twitter|linkedin|youtube|legifrance|europa\.eu|boamp\.fr|accessibilite")
# Ordre de lecture des pièces : le montant des travaux est d'abord dans le règlement
PRIORITES_FICHIER = [re.compile(r"reglement|(^|[^a-z])rc([^a-z]|$)"), re.compile(r"aapc|avis|annonce"),
                     re.compile(r"programme|notice"), re.compile(r"ccap|cctp|cahier")]


def rang_fichier(nom: str) -> int:
    n = _norm(nom.rsplit("/", 1)[-1])
    return next((i for i, motif in enumerate(PRIORITES_FICHIER) if motif.search(n)), len(PRIORITES_FICHIER))


class Lecteur(Source):
    nom = "dce"
    libelle = "Dossiers de consultation"

    def __init__(self, conf=None, client=None):
        super().__init__({"pause_secondes": 1.0, **(conf or {})}, client)

    def obtenir(self, url: str) -> tuple[bytes, str, str]:
        """(contenu, type, adresse finale) — contenu plafonné à OCTETS_MAX."""
        ecart = time.monotonic() - self._derniere
        if ecart < self.pause:
            time.sleep(self.pause - ecart)
        self._derniere = time.monotonic()
        try:
            with self.client.stream("GET", url, timeout=90) as rep:
                if rep.status_code >= 400:
                    raise ErreurSource(f"HTTP {rep.status_code}")
                morceaux, total = [], 0
                for m in rep.iter_bytes(1 << 16):
                    total += len(m)
                    if total > OCTETS_MAX:
                        raise ErreurSource(f"fichier trop lourd (> {OCTETS_MAX // 2**20} Mo)")
                    morceaux.append(m)
                nom = rep.headers.get("content-disposition", "")
                return b"".join(morceaux), f"{rep.headers.get('content-type', '')} {nom}", str(rep.url)
        except Exception as e:  # noqa: BLE001
            if isinstance(e, ErreurSource):
                raise
            raise ErreurSource(f"{type(e).__name__} : {e}") from e


# ---------------------------------------------------------------------------- textes
def nature(contenu: bytes, entete: str) -> str:
    if contenu[:5] == b"%PDF-":
        return "pdf"
    if contenu[:2] == b"PK":
        return "zip"
    if b"<html" in contenu[:2000].lower() or "html" in entete.lower():
        return "html"
    return "autre"


def texte_pdf(contenu: bytes) -> str:
    from pypdf import PdfReader
    lecteur = PdfReader(io.BytesIO(contenu))
    morceaux = []
    for i, page in enumerate(lecteur.pages):
        if i >= PAGES_PDF_MAX:
            break
        try:
            morceaux.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 — une page illisible n'arrête pas la lecture
            continue
    return "\n".join(morceaux)


def _texte_xml(contenu: bytes) -> str:
    t = re.sub(rb"<[^>]+>", b" ", contenu).decode("utf-8", "ignore")
    return re.sub(r"\s+", " ", t)


def textes_document(contenu: bytes, nom: str = "", profondeur: int = 0) -> list[tuple[str, str]]:
    """[(nom du fichier, texte)] — un document seul ou le contenu d'une archive."""
    n = nature(contenu, nom)
    if n == "pdf":
        return [(nom or "document.pdf", texte_pdf(contenu))]
    if n == "zip":
        try:
            archive = zipfile.ZipFile(io.BytesIO(contenu))
        except zipfile.BadZipFile:
            return []
        noms = set(archive.namelist())
        if "word/document.xml" in noms:                       # DOCX
            return [(nom or "document.docx", _texte_xml(archive.read("word/document.xml")))]
        if "content.xml" in noms and "mimetype" in noms:      # ODT
            return [(nom or "document.odt", _texte_xml(archive.read("content.xml")))]
        sortie = []
        membres = [i for i in archive.infolist() if not i.is_dir() and i.file_size <= OCTETS_MAX]
        membres.sort(key=lambda i: (rang_fichier(i.filename), i.file_size))
        for info in membres[:12]:
            bas = info.filename.lower()
            if not bas.endswith((".pdf", ".docx", ".odt", ".zip")):
                continue
            if bas.endswith(".zip") and profondeur >= 1:
                continue
            try:
                sortie.extend(textes_document(archive.read(info), info.filename, profondeur + 1))
            except Exception as e:  # noqa: BLE001
                log.info("DCE : %s illisible (%s)", info.filename, e)
        return sortie
    return []


# ---------------------------------------------------------------------------- liens
def liens_candidats(page: bytes, adresse: str) -> list[tuple[int, str, str]]:
    """Liens de la page triés du plus prometteur au moins prometteur : (score, url, texte)."""
    try:
        arbre = lhtml.fromstring(page)
    except Exception:  # noqa: BLE001
        return []
    hote = urlparse(adresse).hostname
    vus, sortie = set(), []
    for a in arbre.iter("a"):
        href = (a.get("href") or "").strip()
        texte = " ".join(a.text_content().split())
        indices = _norm(f"{texte} {a.get('title') or ''} {href}")
        if not href or LIEN_EXCLU.search(href.lower()) or LIEN_EXCLU.search(_norm(texte)):
            continue
        url = urljoin(adresse, href)
        if url in vus or url.split("#")[0] == adresse.split("#")[0]:
            continue
        score = 0
        if re.search(r"reglement|(^|[^a-z])rc([^a-z]|$)", indices):
            score += 10
        if re.search(r"dossier de consultation|\bdce\b|telecharg|download|piece", indices):
            score += 6
        if re.search(r"\baapc\b|avis de (publicite|marche)|annonce", indices):
            score += 4
        if re.search(r"\.(pdf|zip|docx|odt)(\?|$)", url.lower()):
            score += 3
        if score and (urlparse(url).hostname == hote or score >= 9):
            vus.add(url)
            sortie.append((score, url, texte[:80]))
    return sorted(sortie, key=lambda x: -x[0])


# ---------------------------------------------------------------------------- passage
def _a_traiter(cx, limite: int) -> list:
    maintenant = datetime.now(timezone.utc)
    recent = (maintenant - timedelta(days=3)).isoformat()
    return cx.execute(
        "SELECT a.uid, a.url_documents FROM avis a LEFT JOIN dce_essais e ON e.uid = a.uid "
        "WHERE a.type='appel' AND a.travaux IS NULL AND a.url_documents IS NOT NULL "
        "AND (a.date_limite IS NULL OR substr(a.date_limite,1,10) >= date('now')) "
        "AND (e.uid IS NULL OR (e.statut IN ('erreur','sans_document') AND e.quand < ?)) "
        "ORDER BY a.date_limite IS NULL, a.date_limite LIMIT ?", (recent, limite)).fetchall()


def _sonde(cx, uid: str, url: str, statut: str, contenu: bytes | None) -> None:
    texte = (contenu or b"")[:300_000].decode("utf-8", "ignore")
    cx.execute("INSERT OR REPLACE INTO sondes (cle, quand, url, statut, contenu) VALUES (?,?,?,?,?)",
               (uid, db.maintenant(), url, statut, texte))
    cx.execute("DELETE FROM sondes WHERE cle NOT IN (SELECT cle FROM sondes ORDER BY quand DESC LIMIT ?)",
               (SONDES_GARDEES,))


def lire_consultation(lecteur: Lecteur, url: str) -> tuple[str, str | None, float | None, str | None, bytes | None]:
    """(statut, détail, travaux, extrait, page) pour une consultation."""
    contenu, entete, finale = lecteur.obtenir(url)
    documents: list[tuple[str, bytes]] = []
    page = None
    if nature(contenu, entete) in ("pdf", "zip"):
        documents.append((finale.rsplit("/", 1)[-1], contenu))
    else:
        page = contenu
        for score, lien, libelle in liens_candidats(contenu, finale)[:DOCS_MAX]:
            try:
                doc, ent, fin = lecteur.obtenir(lien)
            except ErreurSource as e:
                log.info("DCE : %s → %s", lien, e)
                continue
            if nature(doc, ent) in ("pdf", "zip"):
                documents.append((libelle or fin.rsplit("/", 1)[-1], doc))
    if not documents:
        return "sans_document", "aucun document téléchargeable trouvé sur la page", None, None, page
    lus = []
    for nom, doc in documents:
        for fichier, texte in textes_document(doc, nom):
            lus.append(fichier)
            v, extrait = extraire_travaux(texte)
            if v:
                return "travaux", fichier, v, f"[{fichier[:60]}] {extrait}", page
    return "sans_montant", ", ".join(lus)[:300] or "documents sans texte lisible", None, None, page


def traiter() -> dict:
    conf = settings.config().get("dce") or {}
    if conf.get("actif") is False:
        return {}
    limite = int(conf.get("max_par_passage", 150))
    budget = float(conf.get("budget_minutes", 20)) * 60
    lecteur = Lecteur(conf)
    stats = {"lus": 0, "travaux": 0, "sans_montant": 0, "sans_document": 0, "erreur": 0}
    debut = time.monotonic()
    sondes = 0
    with db.session() as cx:
        id_ = db.debut_collecte(cx, "dce")
        for r in _a_traiter(cx, limite):
            if time.monotonic() - debut > budget:
                break
            stats["lus"] += 1
            page = None
            try:
                statut, detail, travaux, extrait, page = lire_consultation(lecteur, r["url_documents"])
            except ErreurSource as e:
                statut, detail, travaux, extrait = "erreur", str(e)[:300], None, None
            except Exception as e:  # noqa: BLE001 — un dossier illisible n'arrête pas le passage
                statut, detail, travaux, extrait = "erreur", f"{type(e).__name__} : {e}"[:300], None, None
            stats[statut] += 1
            if travaux:
                cx.execute("UPDATE avis SET travaux=?, travaux_extrait=?, travaux_source=uid WHERE uid=?",
                           (travaux, extrait, r["uid"]))
            cx.execute("INSERT OR REPLACE INTO dce_essais (uid, quand, statut, detail) VALUES (?,?,?,?)",
                       (r["uid"], db.maintenant(), statut, detail))
            if statut in ("sans_document", "erreur") and sondes < SONDES_PAR_PASSAGE:
                _sonde(cx, r["uid"], r["url_documents"], f"{statut} : {detail}", page)
                sondes += 1
            cx.commit()
        message = (f"{stats['travaux']} montants trouvés, {stats['sans_montant']} dossiers sans montant, "
                   f"{stats['sans_document']} pages sans document, {stats['erreur']} erreurs")
        db.fin_collecte(cx, id_, "ok" if stats["lus"] else "ok", stats["lus"], stats["travaux"],
                        stats["travaux"], message)
    log.info("Dossiers de consultation : %s lus — %s", stats["lus"], message)
    return stats
