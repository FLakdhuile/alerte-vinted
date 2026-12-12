"""
Bot d'alerte Vinted - vinyles japonais (city pop, idoles 80s, jazz-fusion...).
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

# Recherches générales (le filtre vinyle s'applique aussi à elles)
RECHERCHES_GENERALES = [
    "vinyle japonais",
    "vinyle obi",
    "lp japan obi",
]

# Artistes. Chaque annonce doit parler de vinyle (voir MOTS_VINYLE)
# et ne pas être un autre objet (voir MOTS_EXCLUS).
ARTISTES = [
    # --- Les incontournables ---
    "tatsuro yamashita", "mariya takeuchi", "anri", "miki matsubara",
    "taeko ohnuki", "junko yagami", "tomoko aran", "hiroshi sato",
    "kingo hamada", "toshiki kadomatsu", "meiko nakahara", "omega tribe",
    "kiyotaka sugiyama", "carlos toshiki", "junko ohashi", "momoko kikuchi",
    # --- Pionniers (Happy End, Niagara, Tin Pan Alley, YMO) ---
    "eiichi ohtaki", "sugar babe", "haruomi hosono", "shigeru suzuki",
    "happy end vinyle", "tin pan alley", "ginji ito", "yellow magic orchestra",
    "ryuichi sakamoto", "yukihiro takahashi", "akiko yano", "minako yoshida",
    "sadistic mika band", "the sadistics", "moonriders",
    # --- Chanteuses city pop ---
    "yumi matsutoya", "yumi arai", "hitomi tohyama", "takako mamiya",
    "kimiko kasai", "mai yamane", "asami kado", "yurie kokubu", "ami ozaki",
    "kaoru akimoto", "mariko takahashi", "epo vinyle", "rajie vinyle",
    "yasuha", "mayumi itsuwa", "yasuko agawa", "miharu koshi",
    "izumi kobayashi", "hiromi ohta", "akiko kobayashi", "saki kubota",
    "maki asakawa", "sachiko kanenobu", "nanako sato", "midori karashima",
    "chiemi manabe", "reimy", "miki imai", "toko furuuchi", "hi-fi set",
    "yuko hara", "ann lewis", "haruko kuwana", "miyuki nakajima",
    "chiharu matsuyama", "ryoko moriyama", "kahoru kohiruimaki",
    # --- Idoles 80s (kayōkyoku / city pop) ---
    "akina nakamori", "yoko oginome", "seiko matsuda", "hiromi iwasaki",
    "naoko kawai", "miho nakayama", "noriko sakai", "kyoko koizumi",
    "yoshie kashiwabara", "hiroko yakushimaru", "yukiko okada",
    "hiroko taniyama", "tomoyo harada", "momoe yamaguchi", "candies vinyle",
    "pink lady vinyle", "shizuka kudo", "mari iijima", "minako honda",
    "iyo matsumoto", "yuki saito", "yu hayami", "hidemi ishikawa",
    # --- Chanteurs ---
    "makoto matsushita", "akira terao", "takao kisugi", "masaki ueda",
    "junichi inagaki", "kazuhito murata", "kenji omura", "motoharu sano",
    "shogo hamada", "masamichi sugi", "kazumasa oda", "yosui inoue",
    "keisuke kuwata", "toshinobu kubota", "eikichi yazawa", "akira inoue",
    "yoshitaka minami", "shinji harada", "takuro yoshida", "hiromi go",
    "yutaka ozaki", "tetsuji hayashi", "kyohei tsutsumi",
    # --- Groupes ---
    "southern all stars", "off course vinyle", "godiego", "rebecca vinyle",
    "princess princess", "kome kome club", "barbee boys", "c-c-b vinyle",
    "tm network", "anzen chitai", "sing like talking", "original love vinyle",
    "pizzicato five", "flipper's guitar", "piper vinyle", "bread butter japan",
    # --- Jazz-fusion japonais ---
    "masayoshi takanaka", "casiopea", "t-square", "the square vinyle",
    "naniwa express", "kazumi watanabe", "terumasa hino", "sadao watanabe",
    "yasuaki shimizu", "naoya matsuoka", "issei noro", "tetsuo sakurai",
    "masaki matsubara", "jun fukamachi", "yuji ohno", "ryo fukui",
    "hiroshi fukumura",
]

# L'annonce doit contenir au moins un de ces mots (titre ou description)
MOTS_VINYLE = ["vinyl", "vinyle", "vinyles", "lp", "33t", "33 t", "33 tours",
               "45t", "45 tours", "obi", "microsillon"]

# Si le TITRE contient un de ces mots, ce n'est pas un vinyle -> ignoré
MOTS_EXCLUS = [
    "figurine", "figure", "magazine", "revue", "livre", "book", "manga", "bd",
    "poster", "affiche", "t-shirt", "tshirt", "tee", "sweat", "hoodie", "pull",
    "cd", "cds", "cassette", "k7", "dvd", "blu-ray", "bluray", "vhs", "jeu",
    "game", "carte", "card", "pins", "badge", "sac", "tote", "mug", "peluche",
    "robe", "chemise", "veste", "casquette", "montre", "stickers", "sticker",
]

# Pays des vendeurs à ignorer (codes à 2 lettres). Ex : ["US", "GB"]
PAYS_EXCLUS = ["US"]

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
    """Renvoie (annonces déjà vues, recherches déjà faites au moins une fois)."""
    try:
        with open(FICHIER_VUS, encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return set(), set(), {}
    if isinstance(data, list):  # ancien format : on refait un passage silencieux
        return set(data), set(), {}
    return set(data.get("ids", [])), set(data.get("recherches", [])), data.get("pays", {})


def sauver_vus(vus, recherches, a_garder, pays):
    # On garde toujours les annonces visibles en ce moment, plus les 20000 plus récentes
    ids = set(a_garder) | set(sorted(vus, reverse=True)[:20000])
    pays = dict(list(pays.items())[-5000:])  # mémoire des pays des vendeurs
    with open(FICHIER_VUS, "w", encoding="utf-8") as f:
        json.dump({"recherches": sorted(recherches), "pays": pays,
                   "ids": sorted(ids, reverse=True)}, f)


def pays_vendeur(session, item, cache):
    """Code pays du vendeur (ex : FR, IT, US), ou None si inconnu."""
    # Indice gratuit : un prix d'origine en dollars = vendeur américain
    if '"USD"' in json.dumps(item):
        return "US"
    vendeur = item.get("user") or {}
    uid = vendeur.get("id") or item.get("user_id")
    if not uid:
        return None
    uid = str(uid)
    if uid in cache:
        return cache[uid]
    for essai in range(2):
        try:
            r = session.get(f"{DOMAINE}/api/v2/users/{uid}",
                            headers={"Accept": "application/json", "Referer": DOMAINE + "/"},
                            timeout=20)
        except Exception as e:
            print(f"Pays du vendeur {uid} introuvable : {e}")
            return None
        if r.status_code == 429:  # Vinted limite ces demandes : on attend
            time.sleep(min(int(r.headers.get("Retry-After", 60) or 60), 90))
            continue
        break
    if r.status_code != 200:
        print(f"Pays du vendeur {uid} : HTTP {r.status_code}")
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    data = data.get("user", data)
    code = (data.get("country_iso_code") or data.get("country_code") or "").upper() or None
    if code == "UK":
        code = "GB"
    cache[uid] = code
    time.sleep(1)
    return code


def drapeau(code):
    if not code or len(code) != 2:
        return "🏳️ inconnu"
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code) + f" {code}"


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
    params = {"search_text": texte, "order": "newest_first", "per_page": 20, "page": 1}
    r = None
    for essai in range(3):
        r = session.get(API_RECHERCHE, params=params, headers=entetes_api(session), timeout=20)
        if r.status_code == 429:  # trop de requêtes : on souffle un peu
            time.sleep(30)
            continue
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


def _contient(texte, mots):
    return any(re.search(r"(?<!\w)" + re.escape(m) + r"(?!\w)", texte) for m in mots)


def est_un_vinyle(item):
    titre = (item.get("title") or "").lower()
    if _contient(titre, MOTS_EXCLUS):
        return False
    texte = f"{titre} {(item.get('description') or '').lower()}"
    return _contient(texte, MOTS_VINYLE)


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


def alerter(item, ref, pays=None):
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
                {"name": "Vendeur", "value": drapeau(pays), "inline": True},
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
    vus, recherches_connues, cache_pays = charger_vus()
    premier_lancement = not vus  # fichier absent ou vide -> on enregistre sans alerter

    session = nouvelle_session()
    trouves = {}        # toutes les annonces vinyle trouvées
    alertables = set()  # celles venant d'une recherche déjà faite avant
    recherches_ok = set()

    for texte in RECHERCHES_GENERALES + ARTISTES:
        try:
            for item in chercher(session, texte):
                if not est_un_vinyle(item):
                    continue
                trouves[item["id"]] = item
                if texte in recherches_connues:
                    alertables.add(item["id"])
            recherches_ok.add(texte)
        except Exception as e:
            print(f"Erreur sur « {texte} » : {e}")
        time.sleep(1.2)  # rester discret

    nouvelles_recherches = recherches_ok - recherches_connues
    if nouvelles_recherches and not premier_lancement:
        print(f"{len(nouvelles_recherches)} nouvelles recherches : leurs annonces actuelles "
              "sont enregistrées sans alerte.")

    nouveaux = [it for i, it in trouves.items() if i not in vus and i in alertables]

    # Mode test : envoie la dernière annonce trouvée sur Discord pour vérifier que tout marche
    if os.environ.get("TEST_ALERTE", "").lower() == "true":
        if trouves:
            dernier = trouves[max(trouves)]
            pays = pays_vendeur(session, dernier, cache_pays)
            try:
                ref = prix_reference(dernier.get("title", ""))
            except Exception as e:
                print(f"Discogs indisponible : {e}")
                ref = None
            alerter(dernier, ref, pays)
            print(f"TEST : alerte envoyée pour « {dernier.get('title')} » (vendeur : {pays})"
                  f" (Discogs : {'trouvé' if ref else 'pas de référence'})")
        else:
            print("TEST : aucune annonce trouvée, rien à envoyer.")
        if not DISCORD_WEBHOOK:
            print("TEST : le secret DISCORD_WEBHOOK est vide ou absent !")
        if not DISCOGS_TOKEN:
            print("TEST : le secret DISCOGS_TOKEN est vide ou absent !")

    if premier_lancement:
        print(f"Premier lancement : {len(trouves)} annonces existantes enregistrées, pas d'alerte.")
    else:
        for item in sorted(nouveaux, key=lambda x: x["id"]):
            prix, _ = prix_de(item)
            if PRIX_MAX is not None and prix > PRIX_MAX:
                continue
            pays = pays_vendeur(session, item, cache_pays)
            if pays in PAYS_EXCLUS:
                print(f"Ignoré (vendeur {pays}) : {item.get('title')}")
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
                alerter(item, ref, pays)
                print(f"Alerte : {item.get('title')} (vendeur : {pays})")
            except Exception as e:
                print(f"Alerte impossible : {e}")

    vus.update(trouves.keys())
    sauver_vus(vus, recherches_connues | recherches_ok, trouves.keys(), cache_pays)
    print(f"Terminé : {len(trouves)} annonces vues, {len(nouveaux)} nouvelles.")


if __name__ == "__main__":
    main()
