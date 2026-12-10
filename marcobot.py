import discord
from discord.ext import commands, tasks
from discord import app_commands
import os
import json
import random
import uuid
import unicodedata
from datetime import datetime, timedelta

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.voice_states = True

FICHIER_CONFIG = "config_serveurs.json"
FICHIER_BOUTIQUES = "boutiques_serveurs.json"
FICHIER_DONNEES = "donnees_marcobot.json"


# ==========================================
# NORMALISATION DE TEXTE POUR LE QUIZ CHAT
# ==========================================

def normaliser_texte(texte: str) -> str:
    """Met en minuscules, supprime les accents et les espaces superflus."""
    texte_sans_accents = "".join(
        c for c in unicodedata.normalize("NFD", texte.strip().lower())
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(texte_sans_accents.split())


# ==========================================
# SAUVEGARDE & CHARGEMENT JSON GLOBAL
# ==========================================

def charger_config_serveurs():
    """Charge la configuration des salons (général et quiz) depuis le fichier JSON."""
    if not os.path.exists(FICHIER_CONFIG):
        return {}, {}
    try:
        with open(FICHIER_CONFIG, "r", encoding="utf-8") as f:
            data = json.load(f)
            salons_messages = {}
            salons_quiz = {}
            for guild_id_str, val in data.items():
                gid = int(guild_id_str)
                if isinstance(val, int):
                    salons_messages[gid] = val
                elif isinstance(val, dict):
                    if val.get("salon_messages"):
                        salons_messages[gid] = int(val["salon_messages"])
                    if val.get("salon_quiz"):
                        salons_quiz[gid] = int(val["salon_quiz"])
            return salons_messages, salons_quiz
    except (json.JSONDecodeError, OSError, ValueError):
        return {}, {}


def sauvegarder_config_serveurs(salons_messages_dict, salons_quiz_dict):
    """Enregistre la configuration des salons dans le fichier JSON."""
    tous_gids = set(salons_messages_dict.keys()) | set(salons_quiz_dict.keys())
    data_a_sauver = {}
    for gid in tous_gids:
        data_a_sauver[str(gid)] = {
            "salon_messages": salons_messages_dict.get(gid),
            "salon_quiz": salons_quiz_dict.get(gid)
        }
    with open(FICHIER_CONFIG, "w", encoding="utf-8") as f:
        json.dump(data_a_sauver, f, indent=4, ensure_ascii=False)


def charger_boutiques_serveurs():
    """Charge les articles de boutique de chaque serveur depuis le fichier JSON."""
    if not os.path.exists(FICHIER_BOUTIQUES):
        return {}
    try:
        with open(FICHIER_BOUTIQUES, "r", encoding="utf-8") as f:
            data = json.load(f)
            boutiques = {}
            for guild_id_str, articles in data.items():
                liste_propre = []
                for art in articles:
                    copie = dict(art)
                    if copie.get("promo_expiration"):
                        copie["promo_expiration"] = datetime.fromisoformat(copie["promo_expiration"])
                    liste_propre.append(copie)
                boutiques[int(guild_id_str)] = liste_propre
            return boutiques
    except (json.JSONDecodeError, OSError, ValueError):
        return {}


def sauvegarder_boutiques_serveurs(boutiques_dict):
    """Enregistre les boutiques de chaque serveur dans le fichier JSON."""
    data_a_sauver = {}
    for guild_id, articles in boutiques_dict.items():
        liste_serialisee = []
        for art in articles:
            copie = dict(art)
            if isinstance(copie.get("promo_expiration"), datetime):
                copie["promo_expiration"] = copie["promo_expiration"].isoformat()
            liste_serialisee.append(copie)
        data_a_sauver[str(guild_id)] = liste_serialisee
    with open(FICHIER_BOUTIQUES, "w", encoding="utf-8") as f:
        json.dump(data_a_sauver, f, indent=4, ensure_ascii=False)


def charger_donnees_globales():
    """Charge toutes les données persistantes (or, inventaires, quêtes, quiz, cartes, cooldowns)."""
    if not os.path.exists(FICHIER_DONNEES):
        return {}
    try:
        with open(FICHIER_DONNEES, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def sauvegarder_donnees_globales(bot_instance):
    """Sauvegarde toutes les données de jeu et d'administration dans donnees_marcobot.json."""
    quetes_serialisees = []
    for q in bot_instance.quetes_list:
        copie = dict(q)
        role_val = copie.get("role_mention")
        if isinstance(role_val, discord.Role):
            copie["role_mention"] = role_val.id
        quetes_serialisees.append(copie)

    roles_temp_serialises = []
    for item in bot_instance.roles_temporaires:
        copie = dict(item)
        if isinstance(copie.get("expiration"), datetime):
            copie["expiration"] = copie["expiration"].isoformat()
        roles_temp_serialises.append(copie)

    dernieres_quetes_serialisees = {
        f"{uid}:{qid}": dt.isoformat()
        for (uid, qid), dt in bot_instance.dernieres_quetes.items()
    }

    data = {
        "user_money": {str(uid): montant for uid, montant in bot_instance.user_money.items()},
        "user_inventories": {str(uid): inv for uid, inv in bot_instance.user_inventories.items()},
        "quetes_list": quetes_serialisees,
        "quiz_list": bot_instance.quiz_list,
        "cartes_list": bot_instance.cartes_list,
        "dernier_tirage": {str(uid): dt.isoformat() for uid, dt in bot_instance.dernier_tirage.items()},
        "dernier_work": {str(uid): dt.isoformat() for uid, dt in bot_instance.dernier_work.items()},
        "dernieres_quetes": dernieres_quetes_serialisees,
        "roles_temporaires": roles_temp_serialises
    }

    with open(FICHIER_DONNEES, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


class MarcoBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

        donnees = charger_donnees_globales()

        quetes_par_defaut = [
            {
                "id": "quete_chat_base",
                "titre": "💬 Participer au chat",
                "description": "Envoyer 5 messages dans les salons du serveur.",
                "recompense_or": 50,
                "objectif_messages": 5,
                "cooldown_heures": 24,
                "role_mention": None,
                "type": "chat"
            },
            {
                "id": "quete_vocal_base",
                "titre": "🎮 Session Vocale",
                "description": "Rejoindre un salon vocal du serveur.",
                "recompense_or": 100,
                "cooldown_heures": 24,
                "role_mention": None,
                "type": "vocal"
            }
        ]

        quiz_par_defaut = [
            {
                "question": "Quel est le langage principal utilisé pour coder marcobot ?",
                "reponse": "Python",
                "recompense_or": 50
            }
        ]

        cartes_par_defaut = [
            {
                "nom": "Pikachu",
                "rarete": "Commun",
                "description": "Une souris électrique pleine d'énergie.",
                "image": "https://images.unsplash.com/photo-1613771404784-3a5686aa2be3?w=500"
            },
            {
                "nom": "Bulbizarre",
                "rarete": "Commun",
                "description": "Il a une graine plantée sur son dos.",
                "image": "https://images.unsplash.com/photo-1642055698714-3d4411fb26fc?w=500"
            },
            {
                "nom": "Dracaufeu",
                "rarete": "Légendaire",
                "description": "Un dragon de feu surpuissant et redouté.",
                "image": "https://images.unsplash.com/photo-1607604276583-eef5d076aa5f?w=500"
            },
            {
                "nom": "Mewtwo",
                "rarete": "Épique",
                "description": "Un Pokémon créé par manipulation génétique.",
                "image": "https://images.unsplash.com/photo-1563089145-599997674d42?w=500"
            },
            {
                "nom": "Arcanin",
                "rarete": "Rare",
                "description": "Un Pokémon chien majestueux et très rapide.",
                "image": "https://images.unsplash.com/photo-1543466835-00a7907e9de1?w=500"
            }
        ]

        self.quetes_list = donnees.get("quetes_list", quetes_par_defaut)
        self.quiz_list = donnees.get("quiz_list", quiz_par_defaut)
        for q in self.quiz_list:
            q.setdefault("recompense_or", 50)
        self.cartes_list = donnees.get("cartes_list", cartes_par_defaut)

        self.boutiques_serveurs = charger_boutiques_serveurs()
        self.salons_messages_serveurs, self.salons_quiz_serveurs = charger_config_serveurs()

        # Paniers par membre et serveur : {(guild_id, user_id): {nom_article: quantite}}
        self.paniers = {}

        self.user_money = {
            int(uid): int(montant)
            for uid, montant in donnees.get("user_money", {}).items()
        }
        self.user_inventories = {
            int(uid): inv
            for uid, inv in donnees.get("user_inventories", {}).items()
        }

        self.dernier_tirage = {}
        for uid, iso_str in donnees.get("dernier_tirage", {}).items():
            try:
                self.dernier_tirage[int(uid)] = datetime.fromisoformat(iso_str)
            except ValueError:
                pass

        self.dernier_work = {}
        for uid, iso_str in donnees.get("dernier_work", {}).items():
            try:
                self.dernier_work[int(uid)] = datetime.fromisoformat(iso_str)
            except ValueError:
                pass

        self.dernieres_quetes = {}
        for cle_str, iso_str in donnees.get("dernieres_quetes", {}).items():
            try:
                uid_str, qid = cle_str.split(":", 1)
                self.dernieres_quetes[(int(uid_str), qid)] = datetime.fromisoformat(iso_str)
            except ValueError:
                pass

        self.roles_temporaires = []
        for item in donnees.get("roles_temporaires", []):
            try:
                copie = dict(item)
                if isinstance(copie.get("expiration"), str):
                    copie["expiration"] = datetime.fromisoformat(copie["expiration"])
                self.roles_temporaires.append(copie)
            except ValueError:
                pass

        self.quetes_acceptees = set()
        self.progression_messages = {}
        self.verrou_quetes = set()

        # Quiz actifs par salon : {channel_id: {"question": str, "reponse": str, "recompense_or": int}}
        self.quiz_actifs = {}

    def get_boutique(self, guild_id: int) -> list:
        """Retourne la liste des articles de la boutique du serveur donné."""
        if guild_id not in self.boutiques_serveurs:
            self.boutiques_serveurs[guild_id] = []
        return self.boutiques_serveurs[guild_id]

    def get_panier(self, guild_id: int, user_id: int) -> dict:
        """Retourne le panier {nom_article: quantite} d'un membre sur un serveur."""
        cle = (guild_id, user_id)
        if cle not in self.paniers:
            self.paniers[cle] = {}
        return self.paniers[cle]

    async def setup_hook(self):
        self.add_view(PanneauBoutiqueView(self))
        self.verifier_expirations.start()
        await self.tree.sync()
        print("Commandes synchronisées globalement !")

    @tasks.loop(minutes=1)
    async def verifier_expirations(self):
        """Vérifie chaque minute les rôles temporaires expirés ET les promotions expirées."""
        maintenant = datetime.now()

        a_conserver = []
        roles_modifies = False
        for item in self.roles_temporaires:
            if maintenant >= item["expiration"]:
                roles_modifies = True
                guild = self.get_guild(item["guild_id"])
                if guild:
                    member = guild.get_member(item["user_id"])
                    role = guild.get_role(item["role_id"])
                    if member and role and role in member.roles:
                        try:
                            await member.remove_roles(role, reason="Expiration du rôle temporaire (Boutique)")
                            await member.send(f"⏳ Ton rôle temporaire **{role.name}** sur **{guild.name}** vient d'expirer.")
                        except (discord.Forbidden, discord.HTTPException):
                            pass
            else:
                a_conserver.append(item)

        if roles_modifies:
            self.roles_temporaires = a_conserver
            sauvegarder_donnees_globales(self)

        promo_modifiee = False
        for articles in self.boutiques_serveurs.values():
            for article in articles:
                exp_promo = article.get("promo_expiration")
                if article.get("promo_pourcent", 0) > 0 and exp_promo and maintenant >= exp_promo:
                    article["promo_pourcent"] = 0
                    article["promo_expiration"] = None
                    promo_modifiee = True
        if promo_modifiee:
            sauvegarder_boutiques_serveurs(self.boutiques_serveurs)

    @verifier_expirations.before_loop
    async def before_verifier_expirations(self):
        await self.wait_until_ready()


# ==========================================
# UTILITAIRES DE CALCUL DE PRIX & PROMOS
# ==========================================

def verifier_promo_article(article, boutiques_dict=None):
    exp = article.get("promo_expiration")
    if article.get("promo_pourcent", 0) > 0 and exp and datetime.now() >= exp:
        article["promo_pourcent"] = 0
        article["promo_expiration"] = None
        if boutiques_dict is not None:
            sauvegarder_boutiques_serveurs(boutiques_dict)


def calculer_prix_final(article, boutiques_dict=None):
    verifier_promo_article(article, boutiques_dict)
    prix_base = article["prix"]
    promo = article.get("promo_pourcent", 0)
    if promo > 0:
        montant_enleve = round(prix_base * (promo / 100))
        return max(0, prix_base - montant_enleve)
    return prix_base


def formater_temps_restant(expiration):
    if not expiration:
        return "Illimitée"
    restant = expiration - datetime.now()
    total_sec = int(restant.total_seconds())
    if total_sec <= 0:
        return "Expirée"
    jours, reste = divmod(total_sec, 86400)
    heures, reste = divmod(reste, 3600)
    minutes = reste // 60
    if jours > 0:
        return f"{jours}j {heures}h"
    if heures > 0:
        return f"{heures}h {minutes}m"
    return f"{max(1, minutes)}m"


def est_quete_validee(bot_instance, user_id, quete):
    """Vérifie si l'utilisateur a déjà validé cette quête (cooldown ou unique)."""
    cle = (user_id, quete["id"])
    if cle in bot_instance.verrou_quetes:
        return True
    if cle in bot_instance.dernieres_quetes:
        cooldown_h = quete.get("cooldown_heures", 24)
        if cooldown_h <= 0:
            return True
        if datetime.now() < bot_instance.dernieres_quetes[cle] + timedelta(hours=cooldown_h):
            return True
    return False


# ==========================================
# MODALS & SÉLECTEURS ADMIN POUR /configuration
# ==========================================

class ConfigAjouterObjetModal(discord.ui.Modal):
    def __init__(self, bot_instance, guild_id: int, type_recompense: str, role_choisi: discord.Role = None):
        titres_modal = {
            "role_illimite": "♾️ Nouvel article : Rôle illimité",
            "role_limite": "⏳ Nouvel article : Rôle limité",
            "objet": "🎒 Nouvel article : Objet virtuel",
            "or": "💰 Nouvel article : Argent bonus"
        }
        super().__init__(title=titres_modal.get(type_recompense, "➕ Nouvel article"))
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        self.type_recompense = type_recompense
        self.role_choisi = role_choisi

        self.nom = discord.ui.TextInput(label="Nom de l'article", placeholder="Ex: Rôle VIP", max_length=80)
        self.description = discord.ui.TextInput(label="Description", style=discord.TextStyle.paragraph, max_length=250)
        self.prix = discord.ui.TextInput(label="Prix en pièces d'or", placeholder="Ex: 150", max_length=10)

        self.add_item(self.nom)
        self.add_item(self.description)
        self.add_item(self.prix)

        if self.type_recompense == "role_limite":
            self.duree_input = discord.ui.TextInput(
                label="Durée (ex: 30m, 2h ou 7j)",
                placeholder="Ex: 24h ou 7j ou 30m",
                max_length=15
            )
            self.add_item(self.duree_input)
        elif self.type_recompense == "or":
            self.bonus_or_input = discord.ui.TextInput(
                label="Montant d'argent bonus reçu",
                placeholder="Ex: 500",
                max_length=10
            )
            self.add_item(self.bonus_or_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            prix_val = int(self.prix.value.strip())
            if prix_val <= 0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("❌ Le prix doit être un nombre entier supérieur à 0.", ephemeral=True)
            return

        duree_totale_minutes = None
        duree_affichage = None
        bonus_or_val = 0

        if self.type_recompense == "role_limite":
            texte_duree = self.duree_input.value.strip().lower()
            try:
                if texte_duree.endswith("m"):
                    val = int(texte_duree[:-1].strip())
                    duree_totale_minutes = val
                    duree_affichage = f"{val} minute(s)"
                elif texte_duree.endswith("h"):
                    val = int(texte_duree[:-1].strip())
                    duree_totale_minutes = val * 60
                    duree_affichage = f"{val} heure(s)"
                elif texte_duree.endswith("j") or texte_duree.endswith("d"):
                    val = int(texte_duree[:-1].strip())
                    duree_totale_minutes = val * 1440
                    duree_affichage = f"{val} jour(s)"
                else:
                    val = int(texte_duree)
                    duree_totale_minutes = val * 60
                    duree_affichage = f"{val} heure(s)"
                if val <= 0:
                    raise ValueError
            except ValueError:
                await interaction.response.send_message(
                    "❌ Format de durée invalide. Utilise par exemple `30m`, `2h` ou `7j`.",
                    ephemeral=True
                )
                return

        elif self.type_recompense == "or":
            try:
                bonus_or_val = int(self.bonus_or_input.value.strip())
                if bonus_or_val <= 0:
                    raise ValueError
            except ValueError:
                await interaction.response.send_message("❌ Le montant d'argent bonus doit être supérieur à 0.", ephemeral=True)
                return

        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        boutique_serveur.append({
            "nom": self.nom.value.strip(),
            "description": self.description.value.strip(),
            "prix": prix_val,
            "promo_pourcent": 0,
            "promo_expiration": None,
            "type_recompense": self.type_recompense,
            "role_id": self.role_choisi.id if self.role_choisi else None,
            "duree_totale_minutes": duree_totale_minutes,
            "duree_affichage": duree_affichage,
            "bonus_or": bonus_or_val
        })
        sauvegarder_boutiques_serveurs(self.bot_instance.boutiques_serveurs)

        resume_map = {
            "role_illimite": f"♾️ Rôle illimité : {self.role_choisi.mention}" if self.role_choisi else "♾️ Rôle illimité",
            "role_limite": f"⏳ Rôle limité : {self.role_choisi.mention} pendant **{duree_affichage}**" if self.role_choisi else "⏳ Rôle limité",
            "objet": "🎒 Objet virtuel (inventaire)",
            "or": f"💰 Argent bonus : **+{bonus_or_val} pièces d'or**"
        }

        await interaction.response.send_message(
            f"✅ Article **#{len(boutique_serveur)} - {self.nom.value.strip()}** (**{prix_val} or**) ajouté à la boutique !\n"
            f"**Type :** {resume_map[self.type_recompense]}",
            ephemeral=True
        )


class ConfigRoleArticleSelect(discord.ui.RoleSelect):
    def __init__(self, bot_instance, guild_id: int, type_recompense: str):
        super().__init__(
            placeholder="🎭 Sélectionne le rôle à attribuer...",
            min_values=1,
            max_values=1
        )
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        self.type_recompense = type_recompense

    async def callback(self, interaction: discord.Interaction):
        role_choisi = self.values[0]
        await interaction.response.send_modal(
            ConfigAjouterObjetModal(self.bot_instance, self.guild_id, self.type_recompense, role_choisi)
        )


class ConfigRoleArticleView(discord.ui.View):
    def __init__(self, bot_instance, guild_id: int, type_recompense: str):
        super().__init__(timeout=120.0)
        self.add_item(ConfigRoleArticleSelect(bot_instance, guild_id, type_recompense))


class ConfigTypeArticleSelect(discord.ui.Select):
    def __init__(self, bot_instance, guild_id: int):
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        options = [
            discord.SelectOption(
                label="Rôle illimité",
                description="Attribue un rôle de façon permanente à l'acheteur",
                value="role_illimite",
                emoji="♾️"
            ),
            discord.SelectOption(
                label="Rôle limité",
                description="Attribue un rôle pour une durée définie (minutes, heures, jours)",
                value="role_limite",
                emoji="⏳"
            ),
            discord.SelectOption(
                label="Objet virtuel",
                description="Ajoute un objet collector dans l'inventaire du membre",
                value="objet",
                emoji="🎒"
            ),
            discord.SelectOption(
                label="Argent bonus",
                description="Donne un coffre de pièces d'or à l'acheteur",
                value="or",
                emoji="💰"
            )
        ]
        super().__init__(
            placeholder="Choisis le type d'article à créer...",
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        type_choisi = self.values[0]
        if type_choisi in ["role_illimite", "role_limite"]:
            libelle = "illimité" if type_choisi == "role_illimite" else "limité"
            await interaction.response.send_message(
                f"🎭 Choisis maintenant le rôle **{libelle}** à associer à cet article :",
                view=ConfigRoleArticleView(self.bot_instance, self.guild_id, type_choisi),
                ephemeral=True
            )
        else:
            await interaction.response.send_modal(
                ConfigAjouterObjetModal(self.bot_instance, self.guild_id, type_choisi)
            )


class ConfigTypeArticleView(discord.ui.View):
    def __init__(self, bot_instance, guild_id: int):
        super().__init__(timeout=120.0)
        self.add_item(ConfigTypeArticleSelect(bot_instance, guild_id))


class ConfigAjouterQuizModal(discord.ui.Modal, title="🧠 Ajouter une question de quiz"):
    question = discord.ui.TextInput(
        label="Question du quiz",
        placeholder="Ex: Quelle est la capitale du Togo ?",
        max_length=250
    )
    bonne_reponse = discord.ui.TextInput(
        label="Bonne réponse attendue dans le chat",
        placeholder="Ex: Lomé",
        max_length=100
    )
    recompense_or = discord.ui.TextInput(
        label="Récompense en pièces d'or",
        placeholder="Ex: 100",
        default="50",
        max_length=10
    )

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        q_clean = self.question.value.strip()
        rep_clean = self.bonne_reponse.value.strip()
        try:
            gain = int(self.recompense_or.value.strip())
            if gain <= 0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("❌ La récompense en pièces d'or doit être un nombre supérieur à 0.", ephemeral=True)
            return

        self.bot_instance.quiz_list.append({
            "question": q_clean,
            "reponse": rep_clean,
            "recompense_or": gain
        })
        sauvegarder_donnees_globales(self.bot_instance)

        await interaction.response.send_message(
            f"✅ Quiz ajouté et sauvegardé (Numéro **#{len(self.bot_instance.quiz_list)}**) !\n"
            f"**Question :** {q_clean}\n"
            f"**Réponse attendue :** `{rep_clean}`\n"
            f"**Récompense :** 🪙 **{gain} pièces d'or**",
            ephemeral=True
        )


class ConfigSupprimerQuizModal(discord.ui.Modal, title="🗑️ Supprimer un quiz"):
    numero_input = discord.ui.TextInput(
        label="Numéro du quiz à supprimer (voir /liste_quiz)",
        placeholder="Ex: 1",
        max_length=5
    )

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        try:
            numero = int(self.numero_input.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ Numéro invalide.", ephemeral=True)
            return

        index = numero - 1
        if 0 <= index < len(self.bot_instance.quiz_list):
            quiz_supprime = self.bot_instance.quiz_list.pop(index)
            sauvegarder_donnees_globales(self.bot_instance)
            await interaction.response.send_message(
                f"🗑️ Quiz **#{numero}** supprimé : **{quiz_supprime['question']}**",
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"❌ Numéro invalide. Il y a actuellement **{len(self.bot_instance.quiz_list)}** quiz enregistré(s).",
                ephemeral=True
            )


class ConfigAjouterQueteModal(discord.ui.Modal, title="🌟 Ajouter une quête"):
    titre = discord.ui.TextInput(label="Titre de la quête", placeholder="Ex: 💬 Bavard du jour", max_length=80)
    description = discord.ui.TextInput(label="Objectif / Description", max_length=200)
    recompense_or = discord.ui.TextInput(label="Récompense en pièces d'or", placeholder="Ex: 75", max_length=10)
    type_quete = discord.ui.TextInput(label="Type ('chat' ou 'vocal')", default="chat", max_length=10)
    objectif_messages = discord.ui.TextInput(label="Messages requis (si chat)", default="5", max_length=5)

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        type_clean = self.type_quete.value.strip().lower()
        if type_clean not in ["chat", "vocal"]:
            await interaction.response.send_message("❌ Le type doit être `chat` ou `vocal`.", ephemeral=True)
            return

        try:
            gain = int(self.recompense_or.value.strip())
            obj_msg = max(1, int(self.objectif_messages.value.strip()))
            if gain <= 0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("❌ La récompense et l'objectif doivent être des nombres valides.", ephemeral=True)
            return

        self.bot_instance.quetes_list.append({
            "id": str(uuid.uuid4())[:8],
            "titre": self.titre.value.strip(),
            "description": self.description.value.strip(),
            "recompense_or": gain,
            "objectif_messages": obj_msg,
            "cooldown_heures": 24,
            "role_mention": None,
            "type": type_clean
        })
        sauvegarder_donnees_globales(self.bot_instance)

        await interaction.response.send_message(
            f"✅ Quête **{self.titre.value.strip()}** ({type_clean}, +{gain} or) ajoutée !",
            ephemeral=True
        )


class ConfigGererOrModal(discord.ui.Modal, title="💰 Donner ou retirer de l'or"):
    user_id_input = discord.ui.TextInput(label="ID Discord du membre", placeholder="Ex: 123456789012345678", max_length=25)
    montant_input = discord.ui.TextInput(label="Montant (+ pour donner, - pour retirer)", placeholder="Ex: 100 ou -50", max_length=10)

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        try:
            uid = int(self.user_id_input.value.strip())
            delta = int(self.montant_input.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ ID ou montant invalide.", ephemeral=True)
            return

        nouveau_solde = max(0, self.bot_instance.user_money.get(uid, 0) + delta)
        self.bot_instance.user_money[uid] = nouveau_solde
        sauvegarder_donnees_globales(self.bot_instance)

        await interaction.response.send_message(
            f"✅ Solde de `<@{uid}>` mis à jour : **{nouveau_solde} pièces d'or**.",
            ephemeral=True
        )


# ==========================================
# VUE INTERACTIVE DE CONFIGURATION (/configuration)
# ==========================================

def generer_embed_configuration(bot_instance, guild: discord.Guild) -> discord.Embed:
    salon_actuel_id = bot_instance.salons_messages_serveurs.get(guild.id)
    salon_actuel = guild.get_channel(salon_actuel_id) if salon_actuel_id else None
    etat_salon = salon_actuel.mention if salon_actuel else "*Aucun salon spécifique (salon actif ou système)*"

    salon_quiz_id = bot_instance.salons_quiz_serveurs.get(guild.id)
    salon_quiz = guild.get_channel(salon_quiz_id) if salon_quiz_id else None
    etat_salon_quiz = salon_quiz.mention if salon_quiz else "*Aucun salon dédié (le quiz se lance dans le salon où `/quiz` est tapé)*"

    nb_articles = len(bot_instance.get_boutique(guild.id))

    return discord.Embed(
        title="⚙️ Configuration complète de marcobot",
        description=(
            f"**Salon des messages :** {etat_salon}\n"
            f"**Salon dédié aux quiz :** {etat_salon_quiz}\n"
            f"**Articles boutique :** {nb_articles} • **Quêtes :** {len(bot_instance.quetes_list)} • **Quiz :** {len(bot_instance.quiz_list)}\n\n"
            "Choisis les salons dans les menus déroulants ou utilise les boutons pour gérer les fonctionnalités admin."
        ),
        color=discord.Color.blurple()
    )


class SalonBotSelect(discord.ui.ChannelSelect):
    def __init__(self, bot_instance):
        super().__init__(
            placeholder="📢 Choisis le salon général des messages du bot...",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0
        )
        self.bot_instance = bot_instance

    async def callback(self, interaction: discord.Interaction):
        salon_choisi = self.values[0]
        self.bot_instance.salons_messages_serveurs[interaction.guild.id] = salon_choisi.id
        sauvegarder_config_serveurs(self.bot_instance.salons_messages_serveurs, self.bot_instance.salons_quiz_serveurs)

        embed = generer_embed_configuration(self.bot_instance, interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self.view)


class SalonQuizSelect(discord.ui.ChannelSelect):
    def __init__(self, bot_instance):
        super().__init__(
            placeholder="🧠 Choisis le salon spécifique dédié aux quiz...",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=1
        )
        self.bot_instance = bot_instance

    async def callback(self, interaction: discord.Interaction):
        salon_choisi = self.values[0]
        self.bot_instance.salons_quiz_serveurs[interaction.guild.id] = salon_choisi.id
        sauvegarder_config_serveurs(self.bot_instance.salons_messages_serveurs, self.bot_instance.salons_quiz_serveurs)

        embed = generer_embed_configuration(self.bot_instance, interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self.view)


class ConfigurationView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=180.0)
        self.bot_instance = bot_instance
        self.add_item(SalonBotSelect(bot_instance))
        self.add_item(SalonQuizSelect(bot_instance))

    @discord.ui.button(label="🔄 Reset Salon Général", style=discord.ButtonStyle.secondary, row=2)
    async def reset_salon(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.bot_instance.salons_messages_serveurs.pop(interaction.guild.id, None)
        sauvegarder_config_serveurs(self.bot_instance.salons_messages_serveurs, self.bot_instance.salons_quiz_serveurs)

        embed = generer_embed_configuration(self.bot_instance, interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="🔄 Reset Salon Quiz", style=discord.ButtonStyle.secondary, row=2)
    async def reset_salon_quiz(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.bot_instance.salons_quiz_serveurs.pop(interaction.guild.id, None)
        sauvegarder_config_serveurs(self.bot_instance.salons_messages_serveurs, self.bot_instance.salons_quiz_serveurs)

        embed = generer_embed_configuration(self.bot_instance, interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="➕ Article Boutique", style=discord.ButtonStyle.green, row=3)
    async def btn_ajouter_article(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        await interaction.response.send_message(
            "🛒 Quel type d'article veux-tu ajouter à la boutique ?",
            view=ConfigTypeArticleView(self.bot_instance, interaction.guild.id),
            ephemeral=True
        )

    @discord.ui.button(label="🌟 Ajouter Quête", style=discord.ButtonStyle.blurple, row=3)
    async def btn_ajouter_quete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ConfigAjouterQueteModal(self.bot_instance))

    @discord.ui.button(label="🧠 Ajouter Quiz", style=discord.ButtonStyle.blurple, row=3)
    async def btn_ajouter_quiz(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ConfigAjouterQuizModal(self.bot_instance))

    @discord.ui.button(label="🗑️ Supprimer Quiz", style=discord.ButtonStyle.red, row=4)
    async def btn_supprimer_quiz(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ConfigSupprimerQuizModal(self.bot_instance))

    @discord.ui.button(label="💰 Ajuster Or", style=discord.ButtonStyle.secondary, row=4)
    async def btn_ajuster_or(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ConfigGererOrModal(self.bot_instance))


# ==========================================
# VUES DE LA BOUTIQUE & PANIER FAÇON AMAZON (2 EMBEDS + RETRAIT D'ARTICLE)
# ==========================================

def trouver_article_par_nom(boutique_serveur: list, nom_article: str):
    for art in boutique_serveur:
        if art["nom"] == nom_article:
            return art
    return None


def construire_embeds_boutique_et_panier(bot_instance, guild: discord.Guild, user: discord.Member):
    """Construit l'embed du catalogue (en haut) et l'embed du panier façon Amazon (en dessous)."""
    boutique_serveur = bot_instance.get_boutique(guild.id)
    panier = bot_instance.get_panier(guild.id, user.id)
    solde_user = bot_instance.user_money.get(user.id, 0)

    # 1. Embed Catalogue
    embed_catalogue = discord.Embed(
        title="🛒 Catalogue de la boutique",
        description=(
            f"💰 Ton solde : **{solde_user} pièces d'or**\n"
            "Ajoute des articles à ton panier via le menu déroulant, puis valide ta commande ci-dessous !"
        ),
        color=discord.Color.purple()
    )

    if not boutique_serveur:
        embed_catalogue.add_field(
            name="Boutique vide",
            value="Aucun article n'a encore été créé sur ce serveur.\n*(Les admins peuvent en ajouter avec `/ajouter_objet_boutique` ou `/configuration`)*",
            inline=False
        )
    else:
        for idx, article in enumerate(boutique_serveur[:25], start=1):
            prix_final = calculer_prix_final(article, bot_instance.boutiques_serveurs)
            type_rec = article.get("type_recompense", "objet")

            if type_rec == "role_illimite" and article.get("role_id"):
                role = guild.get_role(article["role_id"])
                badge_recompense = f"\n♾️ **Récompense :** Rôle {role.mention} (Illimité)" if role else "\n♾️ **Récompense :** Rôle illimité"
            elif type_rec == "role_limite" and article.get("role_id"):
                role = guild.get_role(article["role_id"])
                affichage = article.get("duree_affichage", f"{article.get('duree_totale_minutes')} min")
                badge_recompense = f"\n⏳ **Récompense :** Rôle {role.mention} (**{affichage}**)" if role else f"\n⏳ **Récompense :** Rôle limité (**{affichage}**)"
            elif type_rec == "or":
                badge_recompense = f"\n💰 **Récompense :** +{article.get('bonus_or', 0)} pièces d'or"
            else:
                badge_recompense = "\n🎒 **Récompense :** Objet virtuel"

            promo = article.get("promo_pourcent", 0)
            if promo > 0:
                temps_promo = formater_temps_restant(article.get("promo_expiration"))
                info_temps = f" • Fin dans {temps_promo}" if article.get("promo_expiration") else ""
                affichage_prix = f"🔥 **-{promo}%{info_temps}** | ~~{article['prix']}~~ ➔ **🪙 {prix_final} or**"
            else:
                affichage_prix = f"🪙 {prix_final} or"

            embed_catalogue.add_field(
                name=f"#{idx} - {article['nom']} ({affichage_prix})",
                value=f"{article['description']}{badge_recompense}",
                inline=False
            )

    # 2. Embed Panier façon Amazon
    embed_panier = discord.Embed(
        title=f"🛍️ Ton Panier — {user.display_name}",
        color=discord.Color.gold()
    )

    total_panier = 0
    total_articles = 0
    lignes_panier = []

    for nom_art in list(panier.keys()):
        art = trouver_article_par_nom(boutique_serveur, nom_art)
        if not art:
            panier.pop(nom_art, None)

    for nom_art, qte in panier.items():
        art = trouver_article_par_nom(boutique_serveur, nom_art)
        if art and qte > 0:
            prix_unitaire = calculer_prix_final(art, bot_instance.boutiques_serveurs)
            sous_total = prix_unitaire * qte
            total_panier += sous_total
            total_articles += qte
            lignes_panier.append(f"• **x{qte}** **{nom_art}** — *{prix_unitaire} or/u* ➔ **🪙 {sous_total} or**")

    if not lignes_panier:
        embed_panier.description = "Ton panier est actuellement vide. Sélectionne un article dans le menu ci-dessus pour l'ajouter !"
        embed_panier.add_field(name="💳 Total de la commande", value="**0 pièce d'or**", inline=True)
        embed_panier.add_field(name="💰 Ton solde", value=f"**{solde_user} pièces d'or**", inline=True)
    else:
        reste_apres = solde_user - total_panier
        statut_solde = "✅ Solde suffisant" if reste_apres >= 0 else f"❌ Il te manque **{abs(reste_apres)} or**"
        embed_panier.description = "\n".join(lignes_panier)
        embed_panier.add_field(name="📦 Articles", value=f"**{total_articles}**", inline=True)
        embed_panier.add_field(name="💳 Total panier", value=f"**🪙 {total_panier} pièces d'or**", inline=True)
        embed_panier.add_field(name="💰 Ton solde", value=f"**{solde_user} or** ({statut_solde})", inline=True)

    return [embed_catalogue, embed_panier]


class RetirerDuPanierSelect(discord.ui.Select):
    def __init__(self, bot_instance, guild_id: int, user_id: int, parent_message: discord.Message, parent_view: discord.ui.View):
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        self.user_id = user_id
        self.parent_message = parent_message
        self.parent_view = parent_view

        panier = self.bot_instance.get_panier(guild_id, user_id)
        options = []
        for idx, (nom_art, qte) in enumerate(list(panier.items())[:25]):
            options.append(
                discord.SelectOption(
                    label=f"-1 • {nom_art} (actuellement x{qte})"[:100],
                    description="Retire 1 exemplaire de cet article de ton panier",
                    value=str(idx),
                    emoji="➖"
                )
            )

        super().__init__(
            placeholder="Choisis l'article à retirer (-1 exemplaire)...",
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        panier = self.bot_instance.get_panier(self.guild_id, self.user_id)
        cles = list(panier.keys())
        idx = int(self.values[0])

        if not (0 <= idx < len(cles)):
            await interaction.response.edit_message(content="❌ Cet article n'est plus dans ton panier.", view=None)
            return

        nom_art = cles[idx]
        if panier[nom_art] > 1:
            panier[nom_art] -= 1
            msg_info = f"➖ 1 exemplaire de **{nom_art}** retiré (reste **x{panier[nom_art]}** dans le panier)."
        else:
            panier.pop(nom_art, None)
            msg_info = f"🗑️ **{nom_art}** a été retiré de ton panier."

        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        try:
            await self.parent_message.edit(embeds=embeds, view=self.parent_view)
        except discord.HTTPException:
            pass

        await interaction.response.edit_message(content=msg_info, view=None)


class RetirerDuPanierView(discord.ui.View):
    def __init__(self, bot_instance, guild_id: int, user_id: int, parent_message: discord.Message, parent_view: discord.ui.View):
        super().__init__(timeout=60.0)
        self.add_item(RetirerDuPanierSelect(bot_instance, guild_id, user_id, parent_message, parent_view))


class AjouterAuPanierSelect(discord.ui.Select):
    def __init__(self, bot_instance, guild_id: int):
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        boutique_serveur = self.bot_instance.get_boutique(guild_id)

        options = []
        for index, article in enumerate(boutique_serveur[:25]):
            prix_final = calculer_prix_final(article, self.bot_instance.boutiques_serveurs)
            promo = article.get("promo_pourcent", 0)
            tag_promo = f" (-{promo}%)" if promo > 0 else ""

            type_rec = article.get("type_recompense", "objet")
            emoji_map = {
                "role_illimite": "♾️",
                "role_limite": "⏳",
                "or": "💰",
                "objet": "🎒"
            }
            emoji = emoji_map.get(type_rec, "🛒")

            desc_courte = article["description"][:95] + "..." if len(article["description"]) > 95 else article["description"]
            label_option = f"+ Ajouter #{index + 1} • {article['nom']} ({prix_final} or{tag_promo})"

            options.append(
                discord.SelectOption(
                    label=label_option[:100],
                    description=desc_courte,
                    value=str(index),
                    emoji=emoji
                )
            )

        super().__init__(
            placeholder="➕ Choisis un article à ajouter au panier...",
            min_values=1,
            max_values=1,
            options=options,
            row=0
        )

    async def callback(self, interaction: discord.Interaction):
        index = int(self.values[0])
        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)

        if not (0 <= index < len(boutique_serveur)):
            await interaction.response.send_message("❌ Cet article n'est plus disponible.", ephemeral=True)
            return

        article = boutique_serveur[index]
        panier = self.bot_instance.get_panier(self.guild_id, interaction.user.id)
        panier[article["nom"]] = panier.get(article["nom"], 0) + 1

        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        await interaction.response.edit_message(embeds=embeds, view=self.view)


class BoutiqueEtPanierView(discord.ui.View):
    def __init__(self, bot_instance, guild_id: int):
        super().__init__(timeout=180.0)
        self.bot_instance = bot_instance
        self.guild_id = guild_id
        boutique_serveur = bot_instance.get_boutique(guild_id)
        if boutique_serveur:
            self.add_item(AjouterAuPanierSelect(bot_instance, guild_id))

    @discord.ui.button(label="✅ Valider mon panier", style=discord.ButtonStyle.green, row=1)
    async def btn_valider_panier(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return

        panier = self.bot_instance.get_panier(self.guild_id, interaction.user.id)
        if not panier:
            await interaction.response.send_message("🛍️ Ton panier est vide ! Ajoute d'abord un article.", ephemeral=True)
            return

        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        total_a_payer = 0
        items_a_livrer = []

        for nom_art, qte in panier.items():
            art = trouver_article_par_nom(boutique_serveur, nom_art)
            if art and qte > 0:
                prix_unit = calculer_prix_final(art, self.bot_instance.boutiques_serveurs)
                total_a_payer += prix_unit * qte
                items_a_livrer.append((art, qte))

        if not items_a_livrer:
            panier.clear()
            await interaction.response.send_message("❌ Les articles de ton panier ne sont plus disponibles.", ephemeral=True)
            return

        user_id = interaction.user.id
        solde_actuel = self.bot_instance.user_money.get(user_id, 0)

        if solde_actuel < total_a_payer:
            await interaction.response.send_message(
                f"❌ Solde insuffisant ! Ton panier coûte **🪙 {total_a_payer} pièces d'or**, mais tu as **🪙 {solde_actuel} pièces d'or**.",
                ephemeral=True
            )
            return

        self.bot_instance.user_money[user_id] = solde_actuel - total_a_payer
        details_livraison = []

        for art, qte in items_a_livrer:
            type_rec = art.get("type_recompense", "objet")

            if type_rec in ["role_illimite", "role_limite"] and art.get("role_id"):
                role = interaction.guild.get_role(art["role_id"])
                if role:
                    try:
                        await interaction.user.add_roles(role, reason=f"Achat panier boutique : {art['nom']}")
                        if type_rec == "role_limite" and art.get("duree_totale_minutes"):
                            minutes = art["duree_totale_minutes"]
                            affichage = art.get("duree_affichage", f"{minutes} min")
                            expiration = datetime.now() + timedelta(minutes=minutes)
                            self.bot_instance.roles_temporaires.append({
                                "guild_id": interaction.guild.id,
                                "user_id": user_id,
                                "role_id": role.id,
                                "expiration": expiration
                            })
                            details_livraison.append(f"⏳ Rôle **{role.name}** ({affichage})")
                        else:
                            details_livraison.append(f"♾️ Rôle **{role.name}** (illimité)")
                    except discord.Forbidden:
                        details_livraison.append(f"⚠️ Impossible de donner **{role.name}** (permissions)")

            elif type_rec == "or":
                gain_bonus = art.get("bonus_or", 0) * qte
                self.bot_instance.user_money[user_id] += gain_bonus
                details_livraison.append(f"💰 +{gain_bonus} or bonus ({art['nom']} x{qte})")

            if user_id not in self.bot_instance.user_inventories:
                self.bot_instance.user_inventories[user_id] = []

            for _ in range(qte):
                self.bot_instance.user_inventories[user_id].append({
                    "nom": art["nom"],
                    "rarete": "Boutique",
                    "description": art["description"],
                    "image": "https://images.unsplash.com/photo-1513151233558-d860c5398176?w=500"
                })
                if type_rec == "objet":
                    details_livraison.append(f"🎒 {art['nom']}")

        panier.clear()
        sauvegarder_donnees_globales(self.bot_instance)

        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        resume_txt = "\n".join(f"• {d}" for d in details_livraison) if details_livraison else "• Articles ajoutés à l'inventaire"

        await interaction.response.edit_message(embeds=embeds, view=self)
        await interaction.followup.send(
            f"🎉 **Commande validée !** Tu as payé **🪙 {total_a_payer} pièces d'or**.\n{resume_txt}",
            ephemeral=True
        )

    @discord.ui.button(label="➖ Retirer un article", style=discord.ButtonStyle.secondary, row=1)
    async def btn_retirer_article(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        panier = self.bot_instance.get_panier(self.guild_id, interaction.user.id)
        if not panier:
            await interaction.response.send_message("🛍️ Ton panier est déjà vide.", ephemeral=True)
            return

        view_retrait = RetirerDuPanierView(
            self.bot_instance,
            self.guild_id,
            interaction.user.id,
            interaction.message,
            self
        )
        await interaction.response.send_message(
            "➖ Sélectionne l'article dont tu veux retirer **1 exemplaire** :",
            view=view_retrait,
            ephemeral=True
        )

    @discord.ui.button(label="🗑️ Vider le panier", style=discord.ButtonStyle.red, row=1)
    async def btn_vider_panier(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        panier = self.bot_instance.get_panier(self.guild_id, interaction.user.id)
        panier.clear()
        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        await interaction.response.edit_message(embeds=embeds, view=self)


class PanneauBoutiqueView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=None)
        self.bot_instance = bot_instance

    @discord.ui.button(label="🛒 Ouvrir la Boutique", style=discord.ButtonStyle.blurple, custom_id="persistent_open_boutique")
    async def open_boutique(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await interaction.response.send_message("❌ La boutique s'utilise uniquement sur un serveur.", ephemeral=True)
            return

        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        view = BoutiqueEtPanierView(self.bot_instance, interaction.guild.id)
        await interaction.response.send_message(embeds=embeds, view=view, ephemeral=True)


# CRÉATION DE L'OBJET BOT EN PREMIER
bot = MarcoBot()


@bot.event
async def on_ready():
    print(f"Connecté en tant que {bot.user} (ID: {bot.user.id}) sur {len(bot.guilds)} serveur(s).")


def get_bot_message_channel(guild, fallback_channel=None):
    """Récupère le salon configuré via /configuration, ou un salon de secours."""
    salon_id = bot.salons_messages_serveurs.get(guild.id)
    if salon_id:
        channel = guild.get_channel(salon_id)
        if channel:
            return channel
    if fallback_channel:
        return fallback_channel
    if guild.system_channel and guild.system_channel.permissions_for(guild.me).send_messages:
        return guild.system_channel
    for channel in guild.text_channels:
        if channel.permissions_for(guild.me).send_messages:
            return channel
    return None


def get_quiz_channel(guild, fallback_channel):
    """Récupère le salon dédié aux quiz configuré par les admins, sinon le salon courant."""
    salon_quiz_id = bot.salons_quiz_serveurs.get(guild.id)
    if salon_quiz_id:
        channel = guild.get_channel(salon_quiz_id)
        if channel:
            return channel
    return fallback_channel


# ==========================================
# 0. COMMANDE /configuration PAR SERVEUR
# ==========================================

@bot.tree.command(name="configuration", description="[Admin] Panneau de configuration complet du bot sur ce serveur.")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def configuration(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    embed = generer_embed_configuration(bot, interaction.guild)
    view = ConfigurationView(bot)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# ==========================================
# 0A. ÉCOUTEUR DE MESSAGES (DÉTECTION QUIZ + QUÊTE CHAT)
# ==========================================
@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return

    user_id = message.author.id
    channel_id = message.channel.id

    # 1. Détection de la bonne réponse au quiz actif dans le salon ciblé
    if channel_id in bot.quiz_actifs:
        salon_quiz_config_id = bot.salons_quiz_serveurs.get(message.guild.id)
        if salon_quiz_config_id is None or channel_id == salon_quiz_config_id:
            quiz_en_cours = bot.quiz_actifs[channel_id]
            if normaliser_texte(message.content) == normaliser_texte(quiz_en_cours["reponse"]):
                quiz_gagne = bot.quiz_actifs.pop(channel_id)
                recompense = quiz_gagne.get("recompense_or", 50)
                reponse_officielle = quiz_gagne["reponse"]

                bot.user_money[user_id] = bot.user_money.get(user_id, 0) + recompense
                sauvegarder_donnees_globales(bot)
                nouveau_solde = bot.user_money[user_id]

                embed_gagnant = discord.Embed(
                    title="🎉 Bonne réponse trouvée !",
                    description=(
                        f"Bravo {message.author.mention} ! La réponse attendue était bien **{reponse_officielle}**.\n\n"
                        f"💰 Tu remportes directement **{recompense} pièces d'or** !\n"
                        f"*(Nouveau solde : **{nouveau_solde} pièces d'or**)*"
                    ),
                    color=discord.Color.green()
                )
                await message.channel.send(embed=embed_gagnant)

    # 2. Progression des quêtes chat acceptées
    for quete in bot.quetes_list:
        if quete.get("type") == "chat":
            cle_suivi = (user_id, quete["id"])

            if cle_suivi not in bot.quetes_acceptees:
                continue

            if est_quete_validee(bot, user_id, quete):
                bot.quetes_acceptees.discard(cle_suivi)
                continue

            bot.progression_messages[cle_suivi] = bot.progression_messages.get(cle_suivi, 0) + 1
            objectif = quete.get("objectif_messages", 5)

            if bot.progression_messages[cle_suivi] >= objectif:
                bot.verrou_quetes.add(cle_suivi)
                bot.quetes_acceptees.discard(cle_suivi)
                bot.dernieres_quetes[cle_suivi] = datetime.now()
                bot.progression_messages[cle_suivi] = 0

                recompense = quete["recompense_or"]
                bot.user_money[user_id] = bot.user_money.get(user_id, 0) + recompense
                sauvegarder_donnees_globales(bot)

                try:
                    target_channel = get_bot_message_channel(message.guild, message.channel)
                    if target_channel:
                        await target_channel.send(
                            f"🎉 Bravo {message.author.mention} ! Tu as validé la quête **{quete['titre']}** et gagné **{recompense} pièces d'or** !"
                        )
                finally:
                    bot.verrou_quetes.discard(cle_suivi)
            break

    await bot.process_commands(message)


# ==========================================
# 0B. ÉCOUTEUR VOCAL (QUÊTE VOCAL)
# ==========================================
@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot:
        return

    if before.channel is None and after.channel is not None:
        user_id = member.id

        for quete in bot.quetes_list:
            if quete.get("type") == "vocal":
                cle_suivi = (user_id, quete["id"])

                if cle_suivi not in bot.quetes_acceptees:
                    continue

                if est_quete_validee(bot, user_id, quete):
                    bot.quetes_acceptees.discard(cle_suivi)
                    continue

                bot.verrou_quetes.add(cle_suivi)
                bot.quetes_acceptees.discard(cle_suivi)
                bot.dernieres_quetes[cle_suivi] = datetime.now()

                recompense = quete["recompense_or"]
                bot.user_money[user_id] = bot.user_money.get(user_id, 0) + recompense
                sauvegarder_donnees_globales(bot)

                try:
                    target_channel = get_bot_message_channel(after.channel.guild, after.channel.guild.system_channel)
                    if target_channel:
                        await target_channel.send(
                            f"🎙️ Bravo {member.mention} ! En rejoignant le salon vocal **{after.channel.name}**, tu as validé la quête **{quete['titre']}** et gagné **{recompense} pièces d'or** !"
                        )
                finally:
                    bot.verrou_quetes.discard(cle_suivi)
                break


# ==========================================
# 1. GESTION DES QUÊTES (SÉLECTIONNEUR + ACCEPTATION OBLIGATOIRE)
# ==========================================

class QueteSelect(discord.ui.Select):
    def __init__(self, bot_instance):
        self.bot_instance = bot_instance
        options = []

        for index, quete in enumerate(self.bot_instance.quetes_list[:25]):
            type_q = quete.get("type", "chat").upper()
            emoji = "🎙️" if type_q == "VOCAL" else "💬"
            desc = f"{quete['description']} (+{quete['recompense_or']} or • {type_q})"
            options.append(
                discord.SelectOption(
                    label=quete["titre"][:100],
                    description=desc[:100],
                    value=str(index),
                    emoji=emoji
                )
            )

        super().__init__(
            placeholder="Choisis une quête à accepter...",
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        index = int(self.values[0])
        if not (0 <= index < len(self.bot_instance.quetes_list)):
            await interaction.response.send_message("❌ Cette quête n'existe plus.", ephemeral=True)
            return

        quete = self.bot_instance.quetes_list[index]
        user_id = interaction.user.id
        cle_suivi = (user_id, quete["id"])

        if est_quete_validee(self.bot_instance, user_id, quete):
            await interaction.response.send_message(
                f"✅ Tu as déjà accompli la quête **{quete['titre']}** ! Reviens plus tard ou choisis une autre quête.",
                ephemeral=True
            )
            return

        if cle_suivi in self.bot_instance.quetes_acceptees:
            await interaction.response.send_message(
                f"⏳ Tu as déjà accepté la quête **{quete['titre']}** ! Accomplis l'objectif maintenant.",
                ephemeral=True
            )
            return

        self.bot_instance.quetes_acceptees.add(cle_suivi)
        self.bot_instance.progression_messages[cle_suivi] = 0

        await interaction.response.send_message(
            f"✅ Quête acceptée : **{quete['titre']}** !\n**Objectif :** {quete['description']}",
            ephemeral=True
        )


class DynamicQueteView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=None)
        if bot_instance.quetes_list:
            self.add_item(QueteSelect(bot_instance))


@bot.tree.command(name="quetes_journalieres", description="Voir et accepter les quêtes journalières.")
@app_commands.describe(role_a_mentionner="Rôle optionnel à mentionner")
async def quetes_journalieres(interaction: discord.Interaction, role_a_mentionner: discord.Role = None):
    embed = discord.Embed(
        title="🌟 Quêtes Journalières",
        description="Sélectionne une quête dans le menu déroulant ci-dessous pour **l'accepter** avant de l'accomplir !",
        color=discord.Color.gold()
    )

    content_text = f"{role_a_mentionner.mention} 📢 **Nouvelles quêtes disponibles !**" if role_a_mentionner else None
    allowed = discord.AllowedMentions(roles=True, everyone=True)

    if not bot.quetes_list:
        embed.add_field(name="Aucune quête", value="Reviens plus tard !", inline=False)
        await interaction.response.send_message(content=content_text, embed=embed, allowed_mentions=allowed)
    else:
        for i, q in enumerate(bot.quetes_list[:25], start=1):
            embed.add_field(
                name=f"Quête #{i} : {q['titre']}",
                value=f"**Objectif :** {q['description']}\n**Récompense :** {q['recompense_or']} pièces d'or\n**Type :** {q.get('type', 'chat').upper()}",
                inline=False
            )

        view = DynamicQueteView(bot)
        await interaction.response.send_message(content=content_text, embed=embed, view=view, allowed_mentions=allowed)


@bot.tree.command(name="ajouter_quete", description="[Admin] Ajouter une quête (chat ou vocal).")
@app_commands.describe(
    titre="Titre",
    description="Description",
    recompense_or="Pièces d'or",
    type_quete="Choisis entre 'chat' ou 'vocal'",
    objectif_messages="Nombre de messages requis (si quête chat, défaut: 5)",
    renouvelable_24h="True = renouvelable toutes les 24h, False = 1 seule fois par membre",
    role_a_mentionner="Rôle à mentionner"
)
@app_commands.choices(type_quete=[
    app_commands.Choice(name="Chat (messages)", value="chat"),
    app_commands.Choice(name="Vocal (rejoindre un salon)", value="vocal")
])
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def ajouter_quete(
    interaction: discord.Interaction,
    titre: str,
    description: str,
    recompense_or: int,
    type_quete: str = "chat",
    objectif_messages: int = 5,
    renouvelable_24h: bool = True,
    role_a_mentionner: discord.Role = None
):
    bot.quetes_list.append({
        "id": str(uuid.uuid4())[:8],
        "titre": titre,
        "description": description,
        "recompense_or": recompense_or,
        "objectif_messages": max(1, objectif_messages),
        "cooldown_heures": 24 if renouvelable_24h else 0,
        "role_mention": role_a_mentionner.id if role_a_mentionner else None,
        "type": type_quete
    })
    sauvegarder_donnees_globales(bot)

    mode = "renouvelable toutes les 24h" if renouvelable_24h else "unique (1 seule fois par membre)"
    await interaction.response.send_message(f"✅ Quête **{titre}** ({type_quete}, {mode}) ajoutée avec succès !", ephemeral=True)


@bot.tree.command(name="supprimer_quete", description="[Admin] Supprimer une quête.")
@app_commands.describe(numero="Numéro de la quête")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def supprimer_quete(interaction: discord.Interaction, numero: int):
    index = numero - 1
    if 0 <= index < len(bot.quetes_list):
        quete_supprimee = bot.quetes_list.pop(index)
        sauvegarder_donnees_globales(bot)
        await interaction.response.send_message(f"🗑️ Quête **#{numero} - {quete_supprimee['titre']}** supprimée !", ephemeral=True)
    else:
        await interaction.response.send_message("❌ Numéro invalide.", ephemeral=True)


# ==========================================
# 2. GESTION DES QUIZ (DÉTECTION DANS LE SALON CONFIGURÉ + LISTE + SUPPRESSION)
# ==========================================

@bot.tree.command(name="ajouter_quiz", description="[Admin] Ajouter une question de quiz avec sa réponse attendue et sa récompense.")
@app_commands.describe(
    question="La question posée aux membres",
    bonne_reponse="La réponse exacte attendue dans le chat",
    recompense_or="Somme de pièces d'or gagnée par le premier membre qui trouve"
)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def ajouter_quiz(
    interaction: discord.Interaction,
    question: str,
    bonne_reponse: str,
    recompense_or: int
):
    q_clean = question.strip()
    rep_clean = bonne_reponse.strip()

    if not q_clean or not rep_clean:
        await interaction.response.send_message("❌ La question et la bonne réponse ne peuvent pas être vides.", ephemeral=True)
        return

    if recompense_or <= 0:
        await interaction.response.send_message("❌ La récompense en pièces d'or doit être supérieure à 0.", ephemeral=True)
        return

    bot.quiz_list.append({
        "question": q_clean,
        "reponse": rep_clean,
        "recompense_or": recompense_or
    })
    sauvegarder_donnees_globales(bot)

    await interaction.response.send_message(
        f"✅ Quiz ajouté avec succès (Numéro **#{len(bot.quiz_list)}**) !\n"
        f"**Question :** {q_clean}\n"
        f"**Réponse attendue :** `{rep_clean}`\n"
        f"**Récompense :** 🪙 **{recompense_or} pièces d'or**",
        ephemeral=True
    )


@bot.tree.command(name="liste_quiz", description="[Admin] Afficher la liste des quiz enregistrés avec leurs numéros.")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def liste_quiz(interaction: discord.Interaction):
    if not bot.quiz_list:
        await interaction.response.send_message(
            "📭 Aucun quiz n'est enregistré pour le moment. Utilise `/ajouter_quiz` ou `/configuration` pour en créer !",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title=f"🧠 Liste des Quiz enregistrés ({len(bot.quiz_list)})",
        description="Utilise `/quiz numero:<n°>` pour en lancer un précis, ou `/supprimer_quiz numero:<n°>` pour en retirer un.",
        color=discord.Color.blue()
    )

    for idx, q in enumerate(bot.quiz_list[:25], start=1):
        recompense = q.get("recompense_or", 50)
        embed.add_field(
            name=f"Quiz #{idx} — 🪙 {recompense} pièces d'or",
            value=f"**Question :** {q['question']}\n**Réponse attendue :** `{q['reponse']}`",
            inline=False
        )

    if len(bot.quiz_list) > 25:
        embed.set_footer(text=f"Affichage des 25 premiers quiz sur {len(bot.quiz_list)}.")

    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="supprimer_quiz", description="[Admin] Supprimer un quiz enregistré par son numéro.")
@app_commands.describe(numero="Numéro du quiz à supprimer (voir /liste_quiz)")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def supprimer_quiz(interaction: discord.Interaction, numero: int):
    index = numero - 1
    if 0 <= index < len(bot.quiz_list):
        quiz_supprime = bot.quiz_list.pop(index)
        sauvegarder_donnees_globales(bot)
        await interaction.response.send_message(
            f"🗑️ Quiz **#{numero}** supprimé avec succès : **{quiz_supprime['question']}**",
            ephemeral=True
        )
    else:
        await interaction.response.send_message(
            f"❌ Numéro de quiz invalide (choisis un numéro entre **1** et **{len(bot.quiz_list)}**).",
            ephemeral=True
        )


@bot.tree.command(name="quiz", description="Lancer un quiz dans le salon dédié (le premier qui écrit la bonne réponse gagne l'or).")
@app_commands.describe(
    numero="Numéro précis d'un quiz (laisser vide pour un quiz aléatoire)",
    role_a_mentionner="Rôle optionnel à mentionner"
)
async def quiz(interaction: discord.Interaction, numero: int = None, role_a_mentionner: discord.Role = None):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    if not bot.quiz_list:
        await interaction.response.send_message(
            "❌ Aucun quiz disponible. Ajoute-en un avec `/ajouter_quiz` ou `/configuration` !",
            ephemeral=True
        )
        return

    if numero is not None:
        index = numero - 1
        if not (0 <= index < len(bot.quiz_list)):
            await interaction.response.send_message(
                f"❌ Numéro de quiz invalide (choisis entre **1** et **{len(bot.quiz_list)}**).",
                ephemeral=True
            )
            return
        q_data = bot.quiz_list[index]
    else:
        q_data = random.choice(bot.quiz_list)

    salon_cible = get_quiz_channel(interaction.guild, interaction.channel)
    recompense = q_data.get("recompense_or", 50)

    bot.quiz_actifs[salon_cible.id] = {
        "question": q_data["question"],
        "reponse": q_data["reponse"],
        "recompense_or": recompense
    }

    embed = discord.Embed(
        title="🧠 Quiz Event !",
        description=(
            f"**{q_data['question']}**\n\n"
            f"💬 *Écris directement la bonne réponse dans ce salon !*\n"
            f"🏆 **Récompense :** 🪙 **{recompense} pièces d'or** pour le premier qui trouve !"
        ),
        color=discord.Color.blue()
    )

    content_text = f"{role_a_mentionner.mention} 🧠 **Nouveau Quiz Event lancé !**" if role_a_mentionner else None
    allowed = discord.AllowedMentions(roles=True, everyone=True)

    if salon_cible.id != interaction.channel.id:
        await salon_cible.send(content=content_text, embed=embed, allowed_mentions=allowed)
        await interaction.response.send_message(
            f"✅ Le quiz a été lancé dans le salon configuré {salon_cible.mention} !",
            ephemeral=True
        )
    else:
        await interaction.response.send_message(content=content_text, embed=embed, allowed_mentions=allowed)


# ==========================================
# 3. CARTES POKÉMON & TIRAGE 24H
# ==========================================

@bot.tree.command(name="ajouter_carte", description="[Admin] Ajouter une carte.")
@app_commands.describe(nom="Nom", rarete="Rarete", description="Description", lien_image="Lien image")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def ajouter_carte(interaction: discord.Interaction, nom: str, rarete: str, description: str, lien_image: str):
    bot.cartes_list.append({"nom": nom, "rarete": rarete.capitalize(), "description": description, "image": lien_image})
    sauvegarder_donnees_globales(bot)
    await interaction.response.send_message(f"🃏 Carte **{nom}** ajoutée !", ephemeral=True)


@bot.tree.command(name="tirer_carte", description="Tirer ta carte quotidienne (24h).")
async def tirer_carte(interaction: discord.Interaction):
    if not bot.cartes_list:
        await interaction.response.send_message("❌ Aucune carte.", ephemeral=True)
        return

    user_id = interaction.user.id
    maintenant = datetime.now()

    if user_id in bot.dernier_tirage:
        prochain = bot.dernier_tirage[user_id] + timedelta(hours=24)
        if maintenant < prochain:
            restant = prochain - maintenant
            h, m = int(restant.total_seconds() // 3600), int((restant.total_seconds() % 3600) // 60)
            await interaction.response.send_message(f"⏳ Prochain tirage dans **{h}h et {m}min**.", ephemeral=True)
            return

    bot.dernier_tirage[user_id] = maintenant
    if user_id not in bot.user_inventories:
        bot.user_inventories[user_id] = []

    carte = random.choice(bot.cartes_list)
    bot.user_inventories[user_id].append(carte)
    sauvegarder_donnees_globales(bot)

    embed = discord.Embed(title=f"🎴 Tirage de {interaction.user.name} : {carte['nom']}", description=f"**Rareté :** {carte['rarete']}\n{carte['description']}", color=discord.Color.gold())
    embed.set_image(url=carte["image"])
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="inventaire", description="Voir ton inventaire.")
async def inventaire(interaction: discord.Interaction):
    user_inv = bot.user_inventories.get(interaction.user.id, [])
    if not user_inv:
        await interaction.response.send_message("❌ Inventaire vide.", ephemeral=True)
        return
    embed = discord.Embed(title=f"🎒 Inventaire de {interaction.user.name}", color=discord.Color.blurple())
    for idx, c in enumerate(user_inv, start=1):
        embed.add_field(name=f"#{idx} - {c['nom']} ({c['rarete']})", value=c['description'], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ==========================================
# 4. ÉCONOMIE & GESTION ADMIN DE L'OR
# ==========================================

@bot.tree.command(name="solde", description="Voir ton solde ou celui d'un membre.")
async def solde(interaction: discord.Interaction, membre: discord.Member = None):
    cible = membre or interaction.user
    or_actuel = bot.user_money.get(cible.id, 0)
    embed = discord.Embed(title=f"💰 Portefeuille de {cible.name}", description=f"**{or_actuel} pièces d'or**", color=discord.Color.gold())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="top_or", description="Afficher le classement des membres les plus riches du serveur.")
async def top_or(interaction: discord.Interaction):
    joueurs_avec_or = {uid: montant for uid, montant in bot.user_money.items() if montant > 0}
    if not joueurs_avec_or:
        await interaction.response.send_message("📉 Personne n'a encore de pièces d'or sur le serveur !", ephemeral=True)
        return

    classement = sorted(joueurs_avec_or.items(), key=lambda x: x[1], reverse=True)[:10]
    embed = discord.Embed(
        title="🏆 Classement des Plus Riches du Serveur",
        description="Voici les membres possédant le plus de pièces d'or :",
        color=discord.Color.gold()
    )
    medailles = ["🥇", "🥈", "🥉"]

    for rang, (user_id, montant) in enumerate(classement, start=1):
        membre = interaction.guild.get_member(user_id) if interaction.guild else None
        nom_affiche = membre.display_name if membre else f"Utilisateur ({user_id})"
        icone = medailles[rang - 1] if rang <= 3 else f"**#{rang}**"
        embed.add_field(name=f"{icone} — {nom_affiche}", value=f"🪙 **{montant} pièces d'or**", inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="donner_or", description="[Admin] Ajouter des pièces d'or à un membre.")
@app_commands.describe(membre="Membre qui reçoit l'or", montant="Nombre de pièces d'or à ajouter")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def donner_or(interaction: discord.Interaction, membre: discord.Member, montant: int):
    if montant <= 0:
        await interaction.response.send_message("❌ Le montant doit être supérieur à 0.", ephemeral=True)
        return

    bot.user_money[membre.id] = bot.user_money.get(membre.id, 0) + montant
    sauvegarder_donnees_globales(bot)
    nouveau_solde = bot.user_money[membre.id]
    await interaction.response.send_message(
        f"✅ **{montant} pièces d'or** ont été ajoutées à {membre.mention} (Nouveau solde : **{nouveau_solde} pièces d'or**).",
        ephemeral=True
    )


@bot.tree.command(name="retirer_or", description="[Admin] Retirer des pièces d'or à un membre.")
@app_commands.describe(membre="Membre à qui retirer l'or", montant="Nombre de pièces d'or à retirer")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def retirer_or(interaction: discord.Interaction, membre: discord.Member, montant: int):
    if montant <= 0:
        await interaction.response.send_message("❌ Le montant doit être supérieur à 0.", ephemeral=True)
        return

    solde_actuel = bot.user_money.get(membre.id, 0)
    nouveau_solde = max(0, solde_actuel - montant)
    bot.user_money[membre.id] = nouveau_solde
    sauvegarder_donnees_globales(bot)

    await interaction.response.send_message(
        f"🗑️ **{montant} pièces d'or** ont été retirées à {membre.mention} (Nouveau solde : **{nouveau_solde} pièces d'or**).",
        ephemeral=True
    )


@bot.tree.command(name="definir_or", description="[Admin] Fixer exactement le montant d'or d'un membre.")
@app_commands.describe(membre="Membre concerné", montant="Nouveau solde exact en pièces d'or")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def definir_or(interaction: discord.Interaction, membre: discord.Member, montant: int):
    if montant < 0:
        await interaction.response.send_message("❌ Le montant ne peut pas être négatif.", ephemeral=True)
        return

    bot.user_money[membre.id] = montant
    sauvegarder_donnees_globales(bot)
    await interaction.response.send_message(
        f"⚙️ Le solde de {membre.mention} a été fixé à **{montant} pièces d'or**.",
        ephemeral=True
    )


@bot.tree.command(name="work", description="Travailler pour gagner un peu d'or (toutes les 6h).")
async def work(interaction: discord.Interaction):
    user_id = interaction.user.id
    maintenant = datetime.now()
    if user_id in bot.dernier_work and maintenant < bot.dernier_work[user_id] + timedelta(hours=6):
        restant = (bot.dernier_work[user_id] + timedelta(hours=6)) - maintenant
        h, m = int(restant.total_seconds() // 3600), int((restant.total_seconds() % 3600) // 60)
        await interaction.response.send_message(f"⏳ Tu es fatigué. Reviens dans {h}h et {m}min.", ephemeral=True)
        return

    bot.dernier_work[user_id] = maintenant
    gain = random.randint(5, 25)
    bot.user_money[user_id] = bot.user_money.get(user_id, 0) + gain
    sauvegarder_donnees_globales(bot)

    embed = discord.Embed(title="💼 Travail accompli !", description=f"Tu as gagné **{gain} pièces d'or** !", color=discord.Color.green())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="pile_ou_face", description="Parier de l'or.")
@app_commands.choices(choix=[app_commands.Choice(name="Pile", value="Pile"), app_commands.Choice(name="Face", value="Face")])
async def pile_ou_face(interaction: discord.Interaction, choix: str, mise: int):
    user_id = interaction.user.id
    solde_actuel = bot.user_money.get(user_id, 0)
    if mise <= 0 or solde_actuel < mise:
        await interaction.response.send_message("❌ Mise invalide ou solde insuffisant.", ephemeral=True)
        return

    resultat = random.choice(["Pile", "Face"])
    if choix == resultat:
        bot.user_money[user_id] += mise
        embed = discord.Embed(title="🎉 Gagné !", description=f"C'était **{resultat}** ! Tu gagnes +{mise} pièces.", color=discord.Color.green())
    else:
        bot.user_money[user_id] -= mise
        embed = discord.Embed(title="😢 Perdu...", description=f"C'était **{resultat}**... Tu perds -{mise} pièces.", color=discord.Color.red())

    sauvegarder_donnees_globales(bot)
    await interaction.response.send_message(embed=embed)


# ==========================================
# 5. COMMANDES ADMIN DE LA BOUTIQUE (CRÉÉE PAR LES ADMINS PAR SERVEUR)
# ==========================================

@bot.tree.command(name="panneau_boutique", description="[Admin] Poster le message permanent avec le bouton de la boutique.")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def panneau_boutique(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    boutique_serveur = bot.get_boutique(interaction.guild.id)
    embed = discord.Embed(
        title="Bienvenue dans la boutique officielle",
        description="Ajoute des articles dans ton panier puis valide ta commande pour obtenir des rôles, coffres d'or et objets collectors !\n\nAppuie sur **🛒 Ouvrir la Boutique** ci-dessous.",
        color=discord.Color.gold()
    )
    await interaction.channel.send(embed=embed, view=PanneauBoutiqueView(bot))

    info_vide = (
        "\n⚠️ Ta boutique est actuellement vide : utilise `/ajouter_objet_boutique` ou `/configuration` pour créer tes propres articles !"
        if not boutique_serveur else ""
    )
    await interaction.response.send_message(
        f"✅ Panneau permanent de la boutique installé dans ce salon !{info_vide}",
        ephemeral=True
    )


@bot.tree.command(name="ajouter_objet_boutique", description="[Admin] Créer un article dans le catalogue de la boutique de ce serveur.")
@app_commands.describe(
    nom="Nom de l'objet ou accessoire",
    description="Description affichée dans la boutique",
    prix="Prix en pièces d'or",
    type_recompense="Choisis le type de récompense accordé à l'achat",
    role_donne="Le rôle à donner (si rôle limité ou illimité)",
    duree_valeur="Nombre de minutes, d'heures ou de jours (ex: 30, 2, 7)",
    unite_duree="Choisis l'unité de temps (Minutes, Heures ou Jours)",
    bonus_or="Montant d'or gagné (si Argent bonus)"
)
@app_commands.choices(
    type_recompense=[
        app_commands.Choice(name="♾️ Rôle à durée illimitée", value="role_illimite"),
        app_commands.Choice(name="⏳ Rôle à durée limitée", value="role_limite"),
        app_commands.Choice(name="🎒 Objet virtuel (Inventaire)", value="objet"),
        app_commands.Choice(name="💰 Argent bonus", value="or")
    ],
    unite_duree=[
        app_commands.Choice(name="Minutes", value="minutes"),
        app_commands.Choice(name="Heures", value="heures"),
        app_commands.Choice(name="Jours", value="jours")
    ]
)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def ajouter_objet_boutique(
    interaction: discord.Interaction,
    nom: str,
    description: str,
    prix: int,
    type_recompense: str,
    role_donne: discord.Role = None,
    duree_valeur: int = None,
    unite_duree: str = "heures",
    bonus_or: int = 0
):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    if prix <= 0:
        await interaction.response.send_message("❌ Le prix doit être supérieur à 0.", ephemeral=True)
        return

    if type_recompense in ["role_illimite", "role_limite"] and not role_donne:
        await interaction.response.send_message("❌ Tu dois sélectionner un rôle dans `role_donne` !", ephemeral=True)
        return

    duree_totale_minutes = None
    duree_affichage = None

    if type_recompense == "role_limite":
        if not duree_valeur or duree_valeur <= 0:
            await interaction.response.send_message("❌ Tu dois indiquer un nombre dans `duree_valeur` supérieur à 0 !", ephemeral=True)
            return

        if unite_duree == "minutes":
            duree_totale_minutes = duree_valeur
            duree_affichage = f"{duree_valeur} minute(s)"
        elif unite_duree == "heures":
            duree_totale_minutes = duree_valeur * 60
            duree_affichage = f"{duree_valeur} heure(s)"
        elif unite_duree == "jours":
            duree_totale_minutes = duree_valeur * 1440
            duree_affichage = f"{duree_valeur} jour(s)"

    if type_recompense == "or" and bonus_or <= 0:
        await interaction.response.send_message("❌ Tu dois indiquer un montant dans `bonus_or` supérieur à 0 !", ephemeral=True)
        return

    boutique_serveur = bot.get_boutique(interaction.guild.id)
    boutique_serveur.append({
        "nom": nom,
        "description": description,
        "prix": prix,
        "promo_pourcent": 0,
        "promo_expiration": None,
        "type_recompense": type_recompense,
        "role_id": role_donne.id if role_donne else None,
        "duree_totale_minutes": duree_totale_minutes,
        "duree_affichage": duree_affichage,
        "bonus_or": bonus_or if type_recompense == "or" else 0
    })
    sauvegarder_boutiques_serveurs(bot.boutiques_serveurs)

    resume = ""
    if type_recompense == "role_illimite":
        resume = f"♾️ Rôle illimité : {role_donne.mention}"
    elif type_recompense == "role_limite":
        resume = f"⏳ Rôle temporaire : {role_donne.mention} pendant **{duree_affichage}**"
    elif type_recompense == "or":
        resume = f"💰 Argent bonus : **{bonus_or} pièces d'or**"
    else:
        resume = "🎒 Objet virtuel"

    await interaction.response.send_message(
        f"✅ Article **#{len(boutique_serveur)} - {nom}** ajouté à la boutique de **{interaction.guild.name}** pour **{prix} pièces d'or** !\n**Récompense configurée :** {resume}",
        ephemeral=True
    )


@bot.tree.command(name="promo_boutique", description="[Admin] Appliquer une promotion temporaire ou illimitée sur un article.")
@app_commands.describe(
    numero="Numéro de l'article dans la boutique (1, 2, 3...)",
    reduction_pourcent="Pourcentage de réduction (ex: 50 enlève la moitié du prix, 0 annule la promo)",
    duree_valeur="Durée de la promo (laisser vide pour une promo illimitée)",
    unite_duree="Unité de temps de la promo (Minutes, Heures ou Jours)"
)
@app_commands.choices(
    unite_duree=[
        app_commands.Choice(name="Minutes", value="minutes"),
        app_commands.Choice(name="Heures", value="heures"),
        app_commands.Choice(name="Jours", value="jours")
    ]
)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def promo_boutique(
    interaction: discord.Interaction,
    numero: int,
    reduction_pourcent: int,
    duree_valeur: int = None,
    unite_duree: str = "heures"
):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    boutique_serveur = bot.get_boutique(interaction.guild.id)
    index = numero - 1
    if not (0 <= index < len(boutique_serveur)):
        await interaction.response.send_message("❌ Numéro d'article invalide.", ephemeral=True)
        return

    if not (0 <= reduction_pourcent <= 100):
        await interaction.response.send_message("❌ La réduction doit être comprise entre **0%** (annuler) et **100%**.", ephemeral=True)
        return

    article = boutique_serveur[index]

    if reduction_pourcent == 0:
        article["promo_pourcent"] = 0
        article["promo_expiration"] = None
        sauvegarder_boutiques_serveurs(bot.boutiques_serveurs)
        await interaction.response.send_message(
            f"🔄 Promotion retirée sur **{article['nom']}**. Le prix est revenu à **{article['prix']} pièces d'or**.",
            ephemeral=True
        )
        return

    expiration = None
    texte_duree = "durée illimitée"
    if duree_valeur is not None:
        if duree_valeur <= 0:
            await interaction.response.send_message("❌ La durée de la promo doit être supérieure à 0.", ephemeral=True)
            return
        if unite_duree == "minutes":
            expiration = datetime.now() + timedelta(minutes=duree_valeur)
            texte_duree = f"**{duree_valeur} minute(s)**"
        elif unite_duree == "heures":
            expiration = datetime.now() + timedelta(hours=duree_valeur)
            texte_duree = f"**{duree_valeur} heure(s)**"
        elif unite_duree == "jours":
            expiration = datetime.now() + timedelta(days=duree_valeur)
            texte_duree = f"**{duree_valeur} jour(s)**"

    article["promo_pourcent"] = reduction_pourcent
    article["promo_expiration"] = expiration
    sauvegarder_boutiques_serveurs(bot.boutiques_serveurs)
    prix_final = calculer_prix_final(article, bot.boutiques_serveurs)
    montant_enleve = article["prix"] - prix_final

    await interaction.response.send_message(
        f"🔥 Promotion de **-{reduction_pourcent}%** (-{montant_enleve} or) appliquée sur **{article['nom']}** pendant {texte_duree} !\n"
        f"Prix temporaire : ~~{article['prix']}~~ ➔ **{prix_final} pièces d'or** (reviendra à {article['prix']} or automatiquement après).",
        ephemeral=True
    )


@bot.tree.command(name="supprimer_objet_boutique", description="[Admin] Supprimer un article de la boutique de ce serveur.")
@app_commands.describe(numero="Numéro de l'article à retirer")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def supprimer_objet_boutique(interaction: discord.Interaction, numero: int):
    if not interaction.guild:
        await interaction.response.send_message("❌ Utilise cette commande sur un serveur.", ephemeral=True)
        return

    boutique_serveur = bot.get_boutique(interaction.guild.id)
    index = numero - 1
    if 0 <= index < len(boutique_serveur):
        objet_retire = boutique_serveur.pop(index)
        sauvegarder_boutiques_serveurs(bot.boutiques_serveurs)
        await interaction.response.send_message(f"🗑️ L'article **{objet_retire['nom']}** a été retiré de la boutique.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ Numéro d'article invalide.", ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("❌ Accès refusé : cette commande est réservée aux administrateurs.", ephemeral=True)


TOKEN = os.getenv("DISCORD_TOKEN")
if TOKEN:
    bot.run(TOKEN)
else:
    print("Erreur : Token introuvable.")
