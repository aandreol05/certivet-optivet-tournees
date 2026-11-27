import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import customtkinter as ctk
from optimizer import charger_clients_csv, optimiser_tournee
from map_generator import afficher_carte_itineraire

ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")


def extraire_departement(code_postal: str) -> str:
    """Extrait le numéro de département depuis un code postal."""
    cp = str(code_postal).strip().zfill(5)
    if len(cp) < 2 or not cp[:2].isdigit():
        return "??"
    return cp[:2]


class PopupMultiDepartements(ctk.CTkToplevel):
    """Fenêtre compacte permettant de cocher plusieurs départements simultanément."""

    def __init__(self, parent, comptes_depts: dict[str, int], selection_actuelle: set[str], on_change):
        super().__init__(parent)
        self.title("Choisir les départements")
        self.geometry("320x440")
        self.resizable(False, True)

        self.comptes_depts = comptes_depts
        self.on_change = on_change
        self.vars_depts: dict[str, ctk.BooleanVar] = {}

        # Positionnement juste sous le bouton parent
        x = parent.winfo_rootx() + 30
        y = parent.winfo_rooty() + 145
        self.geometry(f"+{x}+{y}")

        # Barre de raccourcis Tous / Aucun
        barre_haut = ctk.CTkFrame(self, fg_color="transparent")
        barre_haut.pack(fill="x", padx=14, pady=(12, 8))

        ctk.CTkButton(
            barre_haut,
            text="Tout cocher",
            fg_color="#2e7d32",
            hover_color="#1b5e20",
            height=28,
            width=135,
            command=self._tout_cocher
        ).pack(side="left")

        ctk.CTkButton(
            barre_haut,
            text="Tout décocher",
            fg_color="#64748b",
            hover_color="#475569",
            height=28,
            width=135,
            command=self._tout_decocher
        ).pack(side="right")

        # Liste défilante des départements
        zone_scroll = ctk.CTkScrollableFrame(self, corner_radius=8)
        zone_scroll.pack(fill="both", expand=True, padx=14, pady=4)

        for dept in sorted(self.comptes_depts.keys()):
            nb = self.comptes_depts[dept]
            var = ctk.BooleanVar(value=(dept in selection_actuelle))
            self.vars_depts[dept] = var

            chk = ctk.CTkCheckBox(
                zone_scroll,
                text=f"Dép. {dept}  ({nb} clinique{'s' if nb > 1 else ''})",
                variable=var,
                font=ctk.CTkFont(size=13),
                command=self._notifier_changement
            )
            chk.pack(anchor="w", padx=8, pady=5)

        # Bouton Valider / Fermer
        ctk.CTkButton(
            self,
            text="Valider",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=34,
            command=self.destroy
        ).pack(fill="x", padx=14, pady=(8, 12))

        self.transient(parent)
        self.grab_set()
        self.after(60, self.lift)

    def _tout_cocher(self):
        for var in self.vars_depts.values():
            var.set(True)
        self._notifier_changement()

    def _tout_decocher(self):
        for var in self.vars_depts.values():
            var.set(False)
        self._notifier_changement()

    def _notifier_changement(self):
        nouveaux = {dept for dept, var in self.vars_depts.items() if var.get()}
        self.on_change(nouveaux)


class OptiVetApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("OptiVet — Planificateur de Tournées par Ville & Département")
        self.geometry("1240x780")
        self.minsize(1040, 660)

        self.df_clients = None
        self.tous_depts: set[str] = set()
        self.depts_selectionnes: set[str] = set()
        self.comptes_depts: dict[str, int] = {}

        self.indices_selectionnes: set[int] = set()
        self.indices_affiches: list[int] = []
        self.df_resultat = None

        self._construire_interface()
        self._charger_donnees_csv()

    def _construire_interface(self):
        # --- EN-TÊTE ---
        header = ctk.CTkFrame(self, fg_color="#1f6aa5", corner_radius=0, height=56)
        header.pack(fill="x")
        header.pack_propagate(False)

        ctk.CTkLabel(
            header,
            text="OptiVet  |  Optimiseur de Tournées Commerciales",
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color="white"
        ).pack(side="left", padx=24)

        ctk.CTkButton(
            header,
            text="Recharger cliniques_test.csv",
            fg_color="#154c79",
            hover_color="#0f385a",
            height=32,
            command=self._charger_donnees_csv
        ).pack(side="right", padx=20)

        # --- CONTENEUR PRINCIPAL EN 2 COLONNES ---
        corps = ctk.CTkFrame(self, fg_color="transparent")
        corps.pack(fill="both", expand=True, padx=16, pady=14)
        corps.grid_columnconfigure(0, weight=4)
        corps.grid_columnconfigure(1, weight=6)
        corps.grid_rowconfigure(0, weight=1)

        # =========================================================
        # COLONNE GAUCHE : FILTRE MULTI-DÉPARTEMENTS & CLIENTS
        # =========================================================
        panneau_gauche = ctk.CTkFrame(corps, corner_radius=10)
        panneau_gauche.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        ctk.CTkLabel(
            panneau_gauche,
            text="1. Sélection des clients à visiter",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#1f3b5c"
        ).pack(anchor="w", padx=15, pady=(12, 8))

        # Ligne de filtres (Multi-Départements + Recherche)
        barre_filtres = ctk.CTkFrame(panneau_gauche, fg_color="transparent")
        barre_filtres.pack(fill="x", padx=15, pady=(0, 8))

        bloc_dept = ctk.CTkFrame(barre_filtres, fg_color="transparent")
        bloc_dept.pack(side="left", padx=(0, 10))
        ctk.CTkLabel(bloc_dept, text="Départements :", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w")
        self.btn_depts = ctk.CTkButton(
            bloc_dept,
            text="Tous ▼",
            width=165,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._ouvrir_popup_depts
        )
        self.btn_depts.pack()

        bloc_rech = ctk.CTkFrame(barre_filtres, fg_color="transparent")
        bloc_rech.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(bloc_rech, text="Recherche (nom, code, CP) :", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w")
        self.entry_recherche = ctk.CTkEntry(bloc_rech, placeholder_text="Ex: FAMILYVETS, 79230, C000...")
        self.entry_recherche.pack(fill="x")
        self.entry_recherche.bind("<KeyRelease>", lambda _: self._appliquer_filtres())

        # Boutons de sélection rapide
        barre_boutons_sel = ctk.CTkFrame(panneau_gauche, fg_color="transparent")
        barre_boutons_sel.pack(fill="x", padx=15, pady=(0, 8))

        ctk.CTkButton(
            barre_boutons_sel,
            text="Garder ce filtre",
            fg_color="#0284c7",
            hover_color="#0369a1",
            height=28,
            width=115,
            command=self._garder_uniquement_filtres
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            barre_boutons_sel,
            text="Tout cocher",
            fg_color="#2e7d32",
            hover_color="#1b5e20",
            height=28,
            width=95,
            command=self._tout_cocher_affiches
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            barre_boutons_sel,
            text="Tout décocher",
            fg_color="#64748b",
            hover_color="#475569",
            height=28,
            width=105,
            command=self._tout_decocher_affiches
        ).pack(side="left")

        # Tableau des clients avec cases à cocher
        cadre_tree_clients = ctk.CTkFrame(panneau_gauche, fg_color="transparent")
        cadre_tree_clients.pack(fill="both", expand=True, padx=15, pady=(0, 8))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background="#ffffff",
            foreground="#1a1a1a",
            rowheight=30,
            fieldbackground="#ffffff",
            font=("Helvetica", 12)
        )
        style.configure(
            "Treeview.Heading",
            background="#e9eef5",
            foreground="#1f3b5c",
            font=("Helvetica", 12, "bold"),
            relief="flat"
        )
        style.map("Treeview", background=[("selected", "#1f6aa5")], foreground=[("selected", "white")])

        cols_clients = ("sel", "dept", "cp", "nom", "tiers")
        self.tree_clients = ttk.Treeview(cadre_tree_clients, columns=cols_clients, show="headings", selectmode="browse")

        self.tree_clients.heading("sel", text="✓")
        self.tree_clients.heading("dept", text="Dép.")
        self.tree_clients.heading("cp", text="CP")
        self.tree_clients.heading("nom", text="Client / Clinique")
        self.tree_clients.heading("tiers", text="Tiers")

        self.tree_clients.column("sel", width=38, anchor="center", stretch=False)
        self.tree_clients.column("dept", width=48, anchor="center", stretch=False)
        self.tree_clients.column("cp", width=65, anchor="center", stretch=False)
        self.tree_clients.column("nom", width=230, anchor="w")
        self.tree_clients.column("tiers", width=85, anchor="center", stretch=False)

        self.tree_clients.tag_configure("coche", background="#eef6ff")
        self.tree_clients.tag_configure("decoche", background="#ffffff", foreground="#6b7280")

        scroll_clients = ttk.Scrollbar(cadre_tree_clients, orient="vertical", command=self.tree_clients.yview)
        self.tree_clients.configure(yscrollcommand=scroll_clients.set)

        self.tree_clients.pack(side="left", fill="both", expand=True)
        scroll_clients.pack(side="right", fill="y")
        self.tree_clients.bind("<ButtonRelease-1>", self._on_clic_client)

        self.lbl_compteur_sel = ctk.CTkLabel(
            panneau_gauche,
            text="0 client sélectionné",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#1f6aa5"
        )
        self.lbl_compteur_sel.pack(anchor="w", padx=15, pady=(0, 12))

        # =========================================================
        # COLONNE DROITE : DÉPART, CALCUL & RÉSULTATS
        # =========================================================
        panneau_droit = ctk.CTkFrame(corps, fg_color="transparent")
        panneau_droit.grid(row=0, column=1, sticky="nsew")

        # Bloc Départ & Lancement
        bloc_depart = ctk.CTkFrame(panneau_droit, corner_radius=10)
        bloc_depart.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            bloc_depart,
            text="2. Point de départ de la tournée",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#1f3b5c"
        ).pack(anchor="w", padx=15, pady=(12, 8))

        ligne_dep = ctk.CTkFrame(bloc_depart, fg_color="transparent")
        ligne_dep.pack(fill="x", padx=15, pady=(0, 10))

        self.entry_depart = ctk.CTkEntry(
            ligne_dep,
            width=280,
            placeholder_text="Ville ou CP (ex: 79000 Niort)"
        )
        self.entry_depart.insert(0, "79000 Niort")
        self.entry_depart.pack(side="left", padx=(0, 15))

        self.var_retour = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            ligne_dep,
            text="Retour au départ en fin de tournée",
            variable=self.var_retour
        ).pack(side="left")

        ligne_go = ctk.CTkFrame(bloc_depart, fg_color="transparent")
        ligne_go.pack(fill="x", padx=15, pady=(0, 12))

        self.btn_lancer = ctk.CTkButton(
            ligne_go,
            text="Optimiser la tournée",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=38,
            width=220,
            command=self.lancer_calcul
        )
        self.btn_lancer.pack(side="left")

        self.lbl_statut = ctk.CTkLabel(
            ligne_go,
            text="Prêt.",
            text_color="#1f6aa5",
            font=ctk.CTkFont(size=13)
        )
        self.lbl_statut.pack(side="left", padx=15)

        # Cartes KPI
        cadre_kpi = ctk.CTkFrame(panneau_droit, fg_color="transparent")
        cadre_kpi.pack(fill="x", pady=(0, 10))

        self.lbl_kpi_temps = self._creer_carte_kpi(cadre_kpi, "TEMPS DE ROUTE TOTAL", "-- h --")
        self.lbl_kpi_dist = self._creer_carte_kpi(cadre_kpi, "DISTANCE TOTALE", "-- km")
        self.lbl_kpi_etapes = self._creer_carte_kpi(cadre_kpi, "ÉTAPES", "--")

        # Tableau des résultats optimisés
        cadre_res = ctk.CTkFrame(panneau_droit, corner_radius=10)
        cadre_res.pack(fill="both", expand=True, pady=(0, 10))

        cols_res = ("ordre", "tiers", "clinique", "ville", "trajet", "distance", "cumul")
        self.tableau_res = ttk.Treeview(cadre_res, columns=cols_res, show="headings", selectmode="browse")

        self.tableau_res.heading("ordre", text="N°")
        self.tableau_res.heading("tiers", text="Tiers")
        self.tableau_res.heading("clinique", text="Client / Clinique")
        self.tableau_res.heading("ville", text="CP & Ville")
        self.tableau_res.heading("trajet", text="Étape")
        self.tableau_res.heading("distance", text="Km")
        self.tableau_res.heading("cumul", text="Cumul")

        self.tableau_res.column("ordre", width=40, anchor="center", stretch=False)
        self.tableau_res.column("tiers", width=85, anchor="center", stretch=False)
        self.tableau_res.column("clinique", width=215, anchor="w")
        self.tableau_res.column("ville", width=165, anchor="w")
        self.tableau_res.column("trajet", width=75, anchor="center", stretch=False)
        self.tableau_res.column("distance", width=65, anchor="center", stretch=False)
        self.tableau_res.column("cumul", width=75, anchor="center", stretch=False)

        self.tableau_res.tag_configure("pair", background="#f7f9fc")
        self.tableau_res.tag_configure("impair", background="#ffffff")
        self.tableau_res.tag_configure("depart", background="#e6f4ea", font=("Helvetica", 12, "bold"))

        scroll_res = ttk.Scrollbar(cadre_res, orient="vertical", command=self.tableau_res.yview)
        self.tableau_res.configure(yscrollcommand=scroll_res.set)

        self.tableau_res.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll_res.pack(side="right", fill="y", padx=(0, 8), pady=8)

        # Actions bas de page
        barre_actions = ctk.CTkFrame(panneau_droit, fg_color="transparent")
        barre_actions.pack(fill="x")

        self.btn_carte = ctk.CTkButton(
            barre_actions,
            text="Afficher la carte interactive",
            fg_color="#2e7d32",
            hover_color="#1b5e20",
            height=38,
            state="disabled",
            command=self.ouvrir_carte
        )
        self.btn_carte.pack(side="left")

        self.btn_exporter = ctk.CTkButton(
            barre_actions,
            text="Exporter la tournée (.xlsx)",
            height=38,
            state="disabled",
            command=self.exporter_excel
        )
        self.btn_exporter.pack(side="right")

    def _creer_carte_kpi(self, parent, titre: str, valeur_defaut: str) -> ctk.CTkLabel:
        carte = ctk.CTkFrame(parent, corner_radius=8)
        carte.pack(side="left", expand=True, fill="x", padx=4)
        ctk.CTkLabel(carte, text=titre, font=ctk.CTkFont(size=11, weight="bold"), text_color="gray").pack(pady=(6, 0))
        lbl_val = ctk.CTkLabel(carte, text=valeur_defaut, font=ctk.CTkFont(size=19, weight="bold"), text_color="#1f6aa5")
        lbl_val.pack(pady=(2, 6))
        return lbl_val

    def _charger_donnees_csv(self):
        try:
            df = charger_clients_csv()
        except Exception as e:
            messagebox.showerror("Erreur fichier clients", str(e))
            return

        df["Dept"] = df["Code_Postal"].apply(extraire_departement)
        self.df_clients = df
        self.indices_selectionnes = set(df.index)

        self.comptes_depts = df["Dept"].value_counts().to_dict()
        self.tous_depts = set(self.comptes_depts.keys())
        self.depts_selectionnes = set(self.tous_depts)

        self._maj_bouton_depts()
        self.entry_recherche.delete(0, tk.END)
        self._appliquer_filtres()
        self.maj_statut(f"{len(df)} clients chargés depuis cliniques_test.csv.")

    def _ouvrir_popup_depts(self):
        if not self.comptes_depts:
            return
        PopupMultiDepartements(
            self,
            self.comptes_depts,
            self.depts_selectionnes,
            on_change=self._on_changement_depts
        )

    def _on_changement_depts(self, nouveaux_depts: set[str]):
        self.depts_selectionnes = nouveaux_depts
        self._maj_bouton_depts()
        self._appliquer_filtres()

    def _maj_bouton_depts(self):
        nb = len(self.depts_selectionnes)
        total = len(self.tous_depts)
        if nb == total:
            texte = f"Tous ({total}) ▼"
        elif nb == 0:
            texte = "Aucun (0) ▼"
        elif nb <= 3:
            liste_triee = ", ".join(sorted(self.depts_selectionnes))
            texte = f"{liste_triee} ▼"
        else:
            texte = f"{nb} dép. choisis ▼"
        self.btn_depts.configure(text=texte)

    def _appliquer_filtres(self):
        if self.df_clients is None:
            return

        df_f = self.df_clients[self.df_clients["Dept"].isin(self.depts_selectionnes)]

        mot = self.entry_recherche.get().strip().lower()
        if mot:
            masque = (
                df_f["Nom"].str.lower().str.contains(mot, na=False)
                | df_f["Code_Postal"].str.lower().str.contains(mot, na=False)
                | df_f["Tiers"].str.lower().str.contains(mot, na=False)
            )
            df_f = df_f[masque]

        self.indices_affiches = list(df_f.index)
        self._rafraichir_liste_clients()

    def _rafraichir_liste_clients(self):
        for item in self.tree_clients.get_children():
            self.tree_clients.delete(item)

        for idx in self.indices_affiches:
            row = self.df_clients.loc[idx]
            est_coche = idx in self.indices_selectionnes
            symbole = "☑" if est_coche else "☐"
            tag = "coche" if est_coche else "decoche"
            self.tree_clients.insert(
                "",
                "end",
                iid=str(idx),
                values=(symbole, row["Dept"], row["Code_Postal"], row["Nom"], row["Tiers"]),
                tags=(tag,)
            )

        self._maj_compteur()

    def _on_clic_client(self, event):
        item_id = self.tree_clients.identify_row(event.y)
        if not item_id:
            return
        idx = int(item_id)
        if idx in self.indices_selectionnes:
            self.indices_selectionnes.remove(idx)
            est_coche = False
        else:
            self.indices_selectionnes.add(idx)
            est_coche = True

        valeurs = list(self.tree_clients.item(item_id, "values"))
        valeurs[0] = "☑" if est_coche else "☐"
        self.tree_clients.item(item_id, values=valeurs, tags=("coche" if est_coche else "decoche",))
        self._maj_compteur()

    def _garder_uniquement_filtres(self):
        self.indices_selectionnes = set(self.indices_affiches)
        self._rafraichir_liste_clients()

    def _tout_cocher_affiches(self):
        self.indices_selectionnes.update(self.indices_affiches)
        self._rafraichir_liste_clients()

    def _tout_decocher_affiches(self):
        self.indices_selectionnes.difference_update(self.indices_affiches)
        self._rafraichir_liste_clients()

    def _maj_compteur(self):
        nb_sel = len(self.indices_selectionnes)
        nb_tot = len(self.df_clients) if self.df_clients is not None else 0
        self.lbl_compteur_sel.configure(text=f"{nb_sel} / {nb_tot} client(s) sélectionné(s)")

    def maj_statut(self, message: str):
        self.lbl_statut.configure(text=message)

    def lancer_calcul(self):
        if self.df_clients is None or not self.indices_selectionnes:
            messagebox.showwarning("Aucune sélection", "Veuillez sélectionner au moins un client à gauche.")
            return

        depart = self.entry_depart.get().strip()
        if not depart:
            messagebox.showwarning("Départ manquant", "Veuillez saisir une ville ou un code postal de départ.")
            return

        df_selection = self.df_clients.loc[sorted(self.indices_selectionnes)].copy()

        self.btn_lancer.configure(state="disabled")
        self.btn_carte.configure(state="disabled")
        self.btn_exporter.configure(state="disabled")

        for item in self.tableau_res.get_children():
            self.tableau_res.delete(item)

        thread = threading.Thread(
            target=self._executer_calcul,
            args=(df_selection, depart, self.var_retour.get()),
            daemon=True
        )
        thread.start()

    def _executer_calcul(self, df_selection, depart, retour):
        try:
            res = optimiser_tournee(
                df_selection,
                depart,
                retour_depart=retour,
                callback_statut=lambda m: self.after(0, self.maj_statut, m)
            )
            self.df_resultat = res
            self.after(0, self._afficher_resultats, res)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("Erreur", str(e)))
            self.after(0, self.maj_statut, "Erreur lors du calcul.")
        finally:
            self.after(0, lambda: self.btn_lancer.configure(state="normal"))

    def _formater_duree(self, minutes: float) -> str:
        total_min = int(round(minutes))
        h = total_min // 60
        m = total_min % 60
        return f"{h}h{m:02d}" if h > 0 else f"{m} min"

    def _afficher_resultats(self, df):
        temps_total = df["Trajet_Etape_Min"].sum()
        dist_total = df["Distance_Etape_Km"].sum()
        nb_etapes = len(df[~df["Clinique"].isin(["DÉPART (Commercial)", "RETOUR DÉPART"])])

        self.lbl_kpi_temps.configure(text=self._formater_duree(temps_total))
        self.lbl_kpi_dist.configure(text=f"{dist_total:.1f} km")
        self.lbl_kpi_etapes.configure(text=str(nb_etapes))
        self.maj_statut("Tournée optimisée !")

        for idx, r in df.iterrows():
            ordre = int(r["Ordre"])
            if ordre == 0:
                trajet_str = "Départ"
                dist_str = "-"
                cumul_str = "0 min"
                tag = "depart"
            else:
                trajet_str = f"+{self._formater_duree(r['Trajet_Etape_Min'])}"
                dist_str = f"{r['Distance_Etape_Km']}"
                cumul_str = self._formater_duree(r["Temps_Cumule_Min"])
                tag = "depart" if r["Clinique"] == "RETOUR DÉPART" else ("pair" if idx % 2 == 0 else "impair")

            self.tableau_res.insert(
                "",
                "end",
                values=(ordre, r["Tiers"], r["Clinique"], r["Ville_CP"], trajet_str, dist_str, cumul_str),
                tags=(tag,)
            )

        self.btn_carte.configure(state="normal")
        self.btn_exporter.configure(state="normal")

    def ouvrir_carte(self):
        if self.df_resultat is not None:
            afficher_carte_itineraire(self.df_resultat)

    def exporter_excel(self):
        if self.df_resultat is not None:
            chemin = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Fichier Excel", "*.xlsx")],
                initialfile="Feuille_de_Route_OptiVet.xlsx"
            )
            if chemin:
                cols = ["Ordre", "Tiers", "Clinique", "Ville_CP", "Trajet_Etape_Min", "Distance_Etape_Km", "Temps_Cumule_Min"]
                self.df_resultat[cols].to_excel(chemin, index=False)
                messagebox.showinfo("Export réussi", f"Fichier enregistré :\n{chemin}")


if __name__ == "__main__":
    app = OptiVetApp()
    app.mainloop()