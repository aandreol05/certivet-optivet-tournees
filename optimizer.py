import os
import sys
import requests
import pandas as pd
from ortools.constraint_solver import routing_enums_pb2, pywrapcp


def chemin_fichier_clients(nom_fichier: str = "cliniques_test.csv") -> str:
    """Trouve automatiquement le fichier CSV à côté du script ou dans le bundle PyInstaller."""
    if getattr(sys, "frozen", False):
        dossier_base = os.path.dirname(sys.executable)
        if not os.path.exists(os.path.join(dossier_base, nom_fichier)) and hasattr(sys, "_MEIPASS"):
            dossier_base = sys._MEIPASS
    else:
        dossier_base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(dossier_base, nom_fichier)


def charger_clients_csv(chemin: str | None = None) -> pd.DataFrame:
    """Charge la liste des clients (Tiers, Nom, Code_Postal)."""
    cible = chemin or chemin_fichier_clients()
    if not os.path.exists(cible):
        raise FileNotFoundError(f"Fichier introuvable : {cible}")

    try:
        df = pd.read_csv(cible, sep=None, engine="python", dtype=str, encoding="utf-8-sig")
    except UnicodeDecodeError:
        df = pd.read_csv(cible, sep=None, engine="python", dtype=str, encoding="cp1252")

    df = df.fillna("")
    df.columns = [c.strip() for c in df.columns]

    # Harmonisation des noms de colonnes
    renommage = {}
    for col in df.columns:
        c_low = col.lower()
        if "tier" in c_low or "code" == c_low:
            renommage[col] = "Tiers"
        elif "nom" in c_low or "clinique" in c_low:
            renommage[col] = "Nom"
        elif "postal" in c_low or "cp" in c_low:
            renommage[col] = "Code_Postal"
    df = df.rename(columns=renommage)

    # Nettoyage des lignes vides ou de totaux éventuels
    df = df[df["Code_Postal"].str.strip() != ""].copy()
    df["Tiers"] = df["Tiers"].str.strip()
    df["Nom"] = df["Nom"].str.strip()
    df["Code_Postal"] = df["Code_Postal"].str.strip().str.replace(r"\.0$", "", regex=True)
    return df.reset_index(drop=True)


def geocoder_depart(saisie: str) -> tuple[float, float, str]:
    """Géocode la ville ou l'adresse de départ saisie par le commercial."""
    url = "https://api-adresse.data.gouv.fr/search/"
    response = requests.get(url, params={"q": saisie, "limit": 1}, timeout=10)
    response.raise_for_status()
    data = response.json()

    if data.get("features"):
        feat = data["features"][0]
        lon, lat = feat["geometry"]["coordinates"]
        libelle = feat["properties"].get("label", saisie)
        return lat, lon, libelle

    raise ValueError(f"Point de départ introuvable : {saisie}")


def geocoder_code_postal(cp: str, cache: dict[str, tuple[float, float, str]]) -> tuple[float, float, str]:
    """
    Convertit un code postal français en (latitude, longitude, 'CP Ville')
    via l'API Adresse de l'État, avec repli automatique pour les codes CEDEX.
    """
    cp_clean = str(cp).strip().zfill(5)
    if cp_clean in cache:
        return cache[cp_clean]

    url = "https://api-adresse.data.gouv.fr/search/"

    # 1. Recherche directe de la commune par code postal
    res = requests.get(url, params={"q": cp_clean, "postcode": cp_clean, "type": "municipality", "limit": 1}, timeout=10)
    data = res.json()
    if data.get("features"):
        feat = data["features"][0]
        lon, lat = feat["geometry"]["coordinates"]
        ville = feat["properties"].get("city", "")
        resultat = (lat, lon, f"{cp_clean} {ville}".strip())
        cache[cp_clean] = resultat
        return resultat

    # 2. Recherche élargie (utile pour les codes CEDEX comme 37076)
    res2 = requests.get(url, params={"q": cp_clean, "limit": 1}, timeout=10)
    data2 = res2.json()
    if data2.get("features"):
        feat = data2["features"][0]
        lon, lat = feat["geometry"]["coordinates"]
        ville = feat["properties"].get("city", "")
        resultat = (lat, lon, f"{cp_clean} {ville}".strip())
        cache[cp_clean] = resultat
        return resultat

    # 3. Repli sur le chef-lieu/commune principale du secteur (ex: 37076 -> 37000)
    cp_generique = cp_clean[:3] + "00"
    res3 = requests.get(url, params={"q": cp_generique, "type": "municipality", "limit": 1}, timeout=10)
    data3 = res3.json()
    if data3.get("features"):
        feat = data3["features"][0]
        lon, lat = feat["geometry"]["coordinates"]
        ville = feat["properties"].get("city", "")
        resultat = (lat, lon, f"{cp_clean} ({ville})".strip())
        cache[cp_clean] = resultat
        return resultat

    raise ValueError(f"Code postal introuvable : {cp_clean}")


def obtenir_matrice_osrm(coords: list[tuple[float, float]]) -> tuple[list[list[int]], list[list[int]]]:
    """Interroge OSRM pour obtenir les temps (secondes) et distances (mètres) sur routes réelles."""
    coords_str = ";".join([f"{lon},{lat}" for lat, lon in coords])
    url = f"http://router.project-osrm.org/table/v1/driving/{coords_str}"
    response = requests.get(url, params={"annotations": "duration,distance"}, timeout=30)
    response.raise_for_status()
    data = response.json()

    if data.get("code") != "Ok":
        raise RuntimeError(f"Erreur OSRM : {data.get('message')}")

    durations = [[int(round(val)) for val in row] for row in data["durations"]]
    distances = [[int(round(val)) for val in row] for row in data["distances"]]
    return durations, distances


def resoudre_tsp(matrice_temps: list[list[int]], retour_depart: bool = True) -> list[int]:
    """Résout l'ordre de visite optimal (Problème du Voyageur de Commerce)."""
    nb_lieux = len(matrice_temps)

    if not retour_depart:
        matrice_etendue = [row + [0] for row in matrice_temps]
        matrice_etendue.append([0] * (nb_lieux + 1))
        manager = pywrapcp.RoutingIndexManager(nb_lieux + 1, 1, [0], [nb_lieux])
    else:
        matrice_etendue = matrice_temps
        manager = pywrapcp.RoutingIndexManager(nb_lieux, 1, 0)

    routing = pywrapcp.RoutingModel(manager)

    def callback_temps(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        return matrice_etendue[from_node][to_node]

    transit_callback_index = routing.RegisterTransitCallback(callback_temps)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_parameters.time_limit.seconds = 5

    solution = routing.SolveWithParameters(search_parameters)
    if not solution:
        raise RuntimeError("Impossible de calculer un itinéraire optimal.")

    ordre_visite = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)
        if node < nb_lieux:
            ordre_visite.append(node)
        index = solution.Value(routing.NextVar(index))

    if retour_depart:
        ordre_visite.append(0)

    return ordre_visite


def optimiser_tournee(
    df_clients: pd.DataFrame,
    ville_depart: str,
    retour_depart: bool = True,
    callback_statut=None
) -> pd.DataFrame:
    """Pipeline complet : géocodage des villes/CP, matrice routière OSRM et optimisation."""
    if callback_statut:
        callback_statut("Localisation du point de départ...")

    lat_dep, lon_dep, libelle_dep = geocoder_depart(ville_depart)
    points = [{
        "Tiers": "DÉPART",
        "Clinique": "DÉPART (Commercial)",
        "Ville_CP": libelle_dep,
        "Lat": lat_dep,
        "Lon": lon_dep
    }]

    cache_cp = {}
    total = len(df_clients)

    for idx, (_, row) in enumerate(df_clients.iterrows(), start=1):
        if callback_statut:
            callback_statut(f"Localisation des villes ({idx}/{total}) : {row['Code_Postal']}...")
        lat, lon, ville_cp = geocoder_code_postal(row["Code_Postal"], cache_cp)
        points.append({
            "Tiers": row["Tiers"],
            "Clinique": row["Nom"],
            "Ville_CP": ville_cp,
            "Lat": lat,
            "Lon": lon
        })

    coords = [(pt["Lat"], pt["Lon"]) for pt in points]

    if callback_statut:
        callback_statut("Calcul des temps de route réels (OSRM)...")
    matrice_temps, matrice_distances = obtenir_matrice_osrm(coords)

    if callback_statut:
        callback_statut("Optimisation de l'ordre des visites...")
    ordre = resoudre_tsp(matrice_temps, retour_depart=retour_depart)

    resultats = []
    temps_cumule_sec = 0

    for etape, idx in enumerate(ordre):
        pt = points[idx]
        if etape == 0:
            temps_etape = 0
            dist_etape = 0
            nom_affiche = pt["Clinique"]
            tiers_affiche = "DÉPART"
        else:
            prev_idx = ordre[etape - 1]
            temps_etape = matrice_temps[prev_idx][idx]
            dist_etape = matrice_distances[prev_idx][idx]
            nom_affiche = "RETOUR DÉPART" if idx == 0 else pt["Clinique"]
            tiers_affiche = "RETOUR" if idx == 0 else pt["Tiers"]

        temps_cumule_sec += temps_etape

        resultats.append({
            "Ordre": etape,
            "Tiers": tiers_affiche,
            "Clinique": nom_affiche,
            "Ville_CP": pt["Ville_CP"],
            "Trajet_Etape_Min": round(temps_etape / 60, 1),
            "Distance_Etape_Km": round(dist_etape / 1000, 1),
            "Temps_Cumule_Min": round(temps_cumule_sec / 60, 1),
            "Lat": pt["Lat"],
            "Lon": pt["Lon"]
        })

    return pd.DataFrame(resultats)