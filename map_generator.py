import math
import os
import tempfile
import webbrowser
import requests
import folium
import pandas as pd


def afficher_carte_itineraire(df_resultat: pd.DataFrame):
    """Affiche le tracé routier réel et les pastilles numérotées sur fond CartoDB Voyager."""
    coords = list(zip(df_resultat["Lat"], df_resultat["Lon"]))
    coords_str = ";".join([f"{lon},{lat}" for lat, lon in coords])

    url = f"http://router.project-osrm.org/route/v1/driving/{coords_str}"
    response = requests.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=20)
    data = response.json()

    carte = folium.Map(location=coords[0], zoom_start=8, tiles=None)

    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap contributors &copy; CARTO",
        name="Plan routier (Voyager)",
        control=True
    ).add_to(carte)

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Carte détaillée (Esri)",
        control=True
    ).add_to(carte)

    if data.get("code") == "Ok":
        route_coords = [[lat, lon] for lon, lat in data["routes"][0]["geometry"]["coordinates"]]
        folium.PolyLine(
            route_coords,
            color="#1f6aa5",
            weight=5,
            opacity=0.85,
            tooltip="Itinéraire routier optimisé"
        ).add_to(carte)

    # Compteur pour décaler légèrement les marqueurs situés dans la même commune
    positions_vues: dict[tuple[float, float], int] = {}

    for _, row in df_resultat.iterrows():
        ordre = int(row["Ordre"])
        lat, lon = float(row["Lat"]), float(row["Lon"])

        if ordre == 0:
            popup_html = f"<b>DÉPART</b><br>{row['Ville_CP']}"
            folium.Marker(
                location=[lat, lon],
                popup=folium.Popup(popup_html, max_width=280),
                tooltip="Départ",
                icon=folium.Icon(color="green", icon="home")
            ).add_to(carte)
            continue

        if row["Clinique"] == "RETOUR DÉPART":
            continue

        cle_pos = (round(lat, 5), round(lon, 5))
        nb_deja = positions_vues.get(cle_pos, 0)
        positions_vues[cle_pos] = nb_deja + 1

        if nb_deja > 0:
            angle = nb_deja * (2 * math.pi / 6)
            lat += 0.0022 * math.cos(angle)
            lon += 0.0030 * math.sin(angle)

        popup_html = (
            f"<b>Étape {ordre} : {row['Clinique']}</b> ({row['Tiers']})<br>"
            f"<b>Ville :</b> {row['Ville_CP']}<br>"
            f"<i>Trajet depuis l'étape préc. : {row['Trajet_Etape_Min']} min ({row['Distance_Etape_Km']} km)</i>"
        )

        badge_html = f"""
        <div style="
            background-color: #1f6aa5;
            color: white;
            font-weight: bold;
            font-size: 13px;
            font-family: Arial, sans-serif;
            border: 2px solid white;
            border-radius: 50%;
            width: 28px;
            height: 28px;
            display: flex;
            align-items: center;
            justify-content: center;
            box-shadow: 0 2px 5px rgba(0,0,0,0.4);
        ">{ordre}</div>
        """

        folium.Marker(
            location=[lat, lon],
            popup=folium.Popup(popup_html, max_width=300),
            tooltip=f"Étape {ordre} — {row['Clinique']} ({row['Ville_CP']})",
            icon=folium.DivIcon(html=badge_html, icon_size=(28, 28), icon_anchor=(14, 14))
        ).add_to(carte)

    folium.LayerControl().add_to(carte)

    if len(coords) > 1:
        carte.fit_bounds(coords, padding=(30, 30))

    fichier_carte = os.path.join(tempfile.gettempdir(), "tournee_veto_optimisee.html")
    carte.save(fichier_carte)
    webbrowser.open(f"file://{fichier_carte}")