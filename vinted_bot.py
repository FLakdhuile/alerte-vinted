"""
Bot d'alerte Vinted - vinyles city pop.
Vérifie les nouvelles annonces et envoie une alerte sur Discord (et/ou ntfy).

Réglages : modifie les listes ci-dessous si tu veux ajouter des artistes
ou changer le prix max.
"""
import json
import os
import re
import statistics
import time

import requests

# ---------- RÉGLAGES ----------
DOMAINE = "https://www.vinted.fr"
PRIX_MAX = None  # ex: 40 pour ignorer tout ce qui dépasse 40 €. None = pas de limite

# Recherches générales (aucun filtre supplémentaire)
RECHERCHES_GENERALES = [
    "city pop vinyle",
    "city pop vinyl",
    "city pop LP",
    "vinyle japonais",
]

# Artistes : on garde l'annonce seulement si le titre/la description parle de vinyle
ARTISTES = [
    "tatsuro yamashita",
    "mariya takeuchi",
    "anri",
    "miki matsubara",
    "taeko ohnuki",
    "junko yagami",
    "tomoko aran",
    "hiroshi sato",
    "kingo hamada",
    "toshiki kadomatsu",
    "meiko nakahara",
    "omega tribe",
    "junko ohashi",
    "momoko kikuchi",
    # Pionniers / Niagara / Happy End
    "eiichi ohtaki",
    "sugar babe",
    "haruomi hosono",
    "shigeru suzuki",
    "yellow magic orchestra",
    "akiko yano",
    "minako yoshida",
    # Chanteuses
    "yumi matsutoya",
    "yumi arai",
    "hitomi tohyama",
    "takako mamiya",
    "kimiko kasai",
    "mai yamane",
    "asami kado",
    "yurie kokubu",
    "ami ozaki",
    "kaoru akimoto",
    "mariko takahashi",
    "akina nakamori",
    "yoko oginome",
    "epo vinyle",        # nom court : on précise "vinyle"
    "rajie vinyle",
    # Chanteurs
    "makoto matsushita",
    "akira terao",
    "takao kisugi",
    "masaki ueda",
    "junichi inagaki",
    "kazuhito murata",
    # Groupes / instrumentaux
    "masayoshi takanaka",
    "casiopea",
    "piper city pop",
    "bread butter japan",
    "jun fukamachi",
]

MOTS_VINYLE = ["vinyl", "vinyle", "lp", "33t", "33 t", "33 tours", "45t", "45 tours", "disque", "obi"]

# Mettre True pour ne recevoir QUE les bonnes et super affaires
SEULEMENT_BONNES_AFFAIRES = False

# Seuils de l'indicateur (prix Vinted divisé par le prix de référence Discogs)
SEUIL_SUPER = 0.6    # 40 % moins cher ou plus -> super affaire
SEUIL_BONNE = 0.9    # 10 % moins cher ou plus -> bonne affaire
SEUIL_CORRECT = 1.15 # jusqu'à 15 % plus cher -> prix correct, au-delà -> cher
# ------------------------------

FICHIER_VUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.json")
DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "").strip()
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
DISCOGS_TOKEN = os.environ.get("DISCOGS_TOKEN", "").strip()

# Mots retirés du titre Vinted avant de chercher sur Discogs
MOTS_PARASITES = set(
    """vinyle vinyles vinyl vinyls lp lps 33t 45t 33 45 tours tour disque disques obi
    city pop citypop japon japan japonais japonaise jap import original originale orig
    rare tres très bon bonne etat état neuf neuve comme edition édition pressage press
    pressing album maxi single ep reissue réédition reedition first 1st avec with the
    de du des le la les et un une en""".split()
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fr-FR,fr;q=0.9",
}


def charger_vus():
    try:
        with open(FICHIER_VUS, encoding="utf-8") as f:
            return set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return None  # premier lancement


def sauver_vus(vus):
    # On garde les 5000 plus récents pour que le fichier reste petit
    ids = sorted(vus, reverse=True)[:5000]
    with open(FICHIER_VUS, "w", encoding="utf-8") as f:
        json.dump(ids, f)


# Depuis septembre 2026, la recherche Vinted est sur api.vinted.fr/svc-catalogue/items
API_RECHERCHE = DOMAINE.replace("://www.", "://api.") + "/svc-catalogue/items"


def nouvelle_session():
    # curl_cffi imite un vrai navigateur Chrome (sinon Vinted peut répondre 403)
    try:
        from curl_cffi import requests as navigateur
        s = navigateur.Session(impersonate="chrome")
    except ImportError:
        s = requests.Session()
        s.headers.update(HEADERS)
    rafraichir_jeton(s)
    return s


def rafraichir_jeton(s):
    # Visiter la page d'accueil donne un jeton anonyme (cookie access_token_web)
    s.get(DOMAINE + "/", timeout=20)
    jeton = s.cookies.get("access_token_web")
    if not jeton:
        print("Attention : Vinted n'a pas donné de jeton (cookie access_token_web absent).")


def entetes_api(s):
    h = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Origin": DOMAINE,
        "Referer": DOMAINE + "/",
    }
    jeton = s.cookies.get("access_token_web")
    if jeton:
        h["Authorization"] = f"Bearer {jeton}"
    anon = s.cookies.get("anon_id")
    if anon:
        h["X-Anon-Id"] = anon
    return h


def chercher(session, texte):
    params = {"search_text": texte, "order": "newest_first", "per_page": 30, "page": 1}
    r = None
    for essai in range(3):
        r = session.get(API_RECHERCHE, params=params, headers=entetes_api(session), timeout=20)
        if r.status_code not in (401, 403):
            break
        time.sleep(2)
        rafraichir_jeton(session)  # jeton expiré ou refusé -> on en reprend un
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code} : {r.text[:200]}")
    data = r.json()
    items = data.get("items")
    if items is None and isinstance(data.get("data"), dict):
        items = data["data"].get("items")
    if items is None:
        raise RuntimeError(f"Réponse inattendue, clés reçues : {list(data)[:10]}")
    return items


def prix_de(item):
    p = item.get("price")
    if isinstance(p, dict):
        try:
            return float(p.get("amount", 0) or 0), p.get("currency_code", "EUR")
        except (TypeError, ValueError):
            return 0.0, "EUR"
    try:
        return float(str(p or 0).replace(",", ".").replace("€", "").strip()), item.get("currency", "EUR")
    except (TypeError, ValueError):
        return 0.0, "EUR"


def parle_de_vinyle(item):
    texte = f"{item.get('title', '')} {item.get('description', '')}".lower()
    return any(m in texte for m in MOTS_VINYLE)


def url_de(item):
    url = item.get("url") or f"/items/{item['id']}"
    return url if url.startswith("http") else DOMAINE + url


def photo_de(item):
    photo = item.get("photo") or {}
    return photo.get("url") or photo.get("full_size_url")


def euros(x):
    return f"{x:.2f} €".replace(".", ",")


def mots_utiles(texte):
    texte = re.sub(r"[^\w\s]", " ", texte.lower())
    return [m for m in texte.split() if m not in MOTS_PARASITES and not m.isdigit() and len(m) > 1]


def prix_reference(titre_vinted):
    """Cherche le vinyle sur Discogs et renvoie le prix de référence.
    Retourne None si rien de fiable n'est trouvé."""
    if not DISCOGS_TOKEN:
        return None
    mots = mots_utiles(titre_vinted)
    if "lot" in mots or len(mots) < 2:  # lots ou titres trop vagues : pas comparable
        return None
    requete = " ".join(mots[:6])

    h = {"Authorization": f"Discogs token={DISCOGS_TOKEN}", "User-Agent": "VintedCityPopBot/1.0"}
    r = requests.get(
        "https://api.discogs.com/database/search",
        params={"q": requete, "type": "release", "format": "Vinyl", "per_page": 5},
        headers=h,
        timeout=20,
    )
    r.raise_for_status()
    resultats = r.json().get("results", [])

    # On ne garde que les résultats qui partagent au moins 2 mots avec l'annonce
    ensemble = set(mots)
    pertinents = [
        res for res in resultats
        if len(ensemble & set(mots_utiles(res.get("title", "")))) >= 2
    ]
    if not pertinents:
        return None

    prix = []
    en_vente = 0
    for res in pertinents[:4]:
        time.sleep(1.1)  # limite Discogs : 60 requêtes / minute
        s = requests.get(
            f"https://api.discogs.com/marketplace/stats/{res['id']}",
            params={"curr_abbr": "EUR"},
            headers=h,
            timeout=20,
        )
        if s.status_code != 200:
            continue
        data = s.json()
        lp = data.get("lowest_price") or {}
        if lp.get("value"):
            prix.append(float(lp["value"]))
            en_vente += int(data.get("num_for_sale") or 0)
    if not prix:
        return None

    meilleur = pertinents[0]
    return {
        "reference": statistics.median(prix),
        "min": min(prix),
        "max": max(prix),
        "en_vente": en_vente,
        "titre": meilleur.get("title", ""),
        "lien": "https://www.discogs.com" + meilleur.get("uri", ""),
    }


def verdict(prix_vinted, ref):
    if not ref:
        return "❔ Pas de référence trouvée", 0x99AAB5, None
    ratio = prix_vinted / ref["reference"]
    if ratio <= SEUIL_SUPER:
        return "🔥 SUPER AFFAIRE", 0xE74C3C, ratio
    if ratio <= SEUIL_BONNE:
        return "✅ Bonne affaire", 0x2ECC71, ratio
    if ratio <= SEUIL_CORRECT:
        return "🟡 Prix correct", 0xF1C40F, ratio
    return "🔴 Plutôt cher", 0x95A5A6, ratio


def alerter(item, ref):
    prix, devise = prix_de(item)
    titre = item.get("title", "Annonce Vinted")
    url = url_de(item)
    photo = photo_de(item)
    prix_txt = f"{prix:.2f} {devise}".replace(".", ",")
    etiquette, couleur, ratio = verdict(prix, ref)

    if ref:
        ecart = (ratio - 1) * 100
        ecart_txt = f"{ecart:+.0f} %".replace("+", "+ ").replace("-", "− ")
        detail_ref = (
            f"{euros(ref['reference'])} ({ecart_txt})\n"
            f"Fourchette : {euros(ref['min'])} – {euros(ref['max'])} · {ref['en_vente']} en vente\n"
            f"[{ref['titre'][:80]}]({ref['lien']})"
        )
    else:
        detail_ref = "Aucun disque correspondant sur Discogs (titre trop vague ou lot)."

    if DISCORD_WEBHOOK:
        embed = {
            "title": titre[:250],
            "url": url,
            "color": couleur,
            "description": f"**{etiquette}**",
            "fields": [
                {"name": "Prix Vinted", "value": prix_txt, "inline": True},
                {"name": "Prix Discogs (moins cher en vente)", "value": detail_ref, "inline": False},
            ],
            "footer": {"text": "Vérifie que c'est bien le même pressage et l'état avant d'acheter"},
        }
        if photo:
            embed["image"] = {"url": photo}
        requests.post(
            DISCORD_WEBHOOK,
            json={"username": "Alerte Vinted", "content": f"📀 Nouveau vinyle city pop — {etiquette}", "embeds": [embed]},
            timeout=20,
        )
        time.sleep(1)  # éviter la limite de Discord

    if NTFY_TOPIC:
        ref_txt = f" · Discogs {euros(ref['reference'])}" if ref else ""
        payload = {"topic": NTFY_TOPIC, "title": f"{etiquette} · {prix_txt}{ref_txt}", "message": titre, "click": url}
        if photo:
            payload["attach"] = photo
        requests.post("https://ntfy.sh", json=payload, timeout=20)


def main():
    vus = charger_vus()
    premier_lancement = not vus  # fichier absent ou vide -> on enregistre sans alerter
    vus = vus or set()

    session = nouvelle_session()
    trouves = {}

    recherches = [(q, False) for q in RECHERCHES_GENERALES] + [(a, True) for a in ARTISTES]
    for texte, filtre_vinyle in recherches:
        try:
            for item in chercher(session, texte):
                if filtre_vinyle and not parle_de_vinyle(item):
                    continue
                trouves[item["id"]] = item
        except Exception as e:
            print(f"Erreur sur « {texte} » : {e}")
        time.sleep(2)  # rester discret

    nouveaux = [it for i, it in trouves.items() if i not in vus]

    # Mode test : envoie la dernière annonce trouvée sur Discord pour vérifier que tout marche
    if os.environ.get("TEST_ALERTE", "").lower() == "true":
        if trouves:
            dernier = trouves[max(trouves)]
            try:
                ref = prix_reference(dernier.get("title", ""))
            except Exception as e:
                print(f"Discogs indisponible : {e}")
                ref = None
            alerter(dernier, ref)
            print(f"TEST : alerte envoyée pour « {dernier.get('title')} »"
                  f" (Discogs : {'trouvé' if ref else 'pas de référence'})")
        else:
            print("TEST : aucune annonce trouvée, rien à envoyer.")
        if not DISCORD_WEBHOOK:
            print("TEST : le secret DISCORD_WEBHOOK est vide ou absent !")
        if not DISCOGS_TOKEN:
            print("TEST : le secret DISCOGS_TOKEN est vide ou absent !")

    if premier_lancement:
        print(f"Premier lancement : {len(nouveaux)} annonces existantes enregistrées, pas d'alerte.")
    else:
        for item in sorted(nouveaux, key=lambda x: x["id"]):
            prix, _ = prix_de(item)
            if PRIX_MAX is not None and prix > PRIX_MAX:
                continue
            try:
                ref = prix_reference(item.get("title", ""))
            except Exception as e:
                print(f"Discogs indisponible : {e}")
                ref = None
            if SEULEMENT_BONNES_AFFAIRES:
                _, _, ratio = verdict(prix, ref)
                if ratio is None or ratio > SEUIL_BONNE:
                    continue
            try:
                alerter(item, ref)
                print(f"Alerte : {item.get('title')}")
            except Exception as e:
                print(f"Alerte impossible : {e}")

    vus.update(trouves.keys())
    sauver_vus(vus)
    print(f"Terminé : {len(trouves)} annonces vues, {len(nouveaux)} nouvelles.")


if __name__ == "__main__":
    main()
