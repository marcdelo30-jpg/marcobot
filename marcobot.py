import discord
from discord.ext import commands, tasks
from discord import app_commands
import os
import json
import random
import uuid
import unicodedata
from datetime import datetime, timedelta

try:
    from groq import AsyncGroq
except ImportError:
    AsyncGroq = None

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.voice_states = True

FICHIER_CONFIG = "config_serveurs.json"
FICHIER_BOUTIQUES = "boutiques_serveurs.json"
FICHIER_DONNEES = "donnees_marcobot.json"
DOSSIER_CARTES = "images_cartes"

os.makedirs(DOSSIER_CARTES, exist_ok=True)

DELAI_REMBOURSEMENT_HEURES = 24


# ==========================================
# NORMALISATION DE TEXTE & UTILITAIRES TEMPS
# ==========================================

def normaliser_texte(texte: str) -> str:
    """Met en minuscules, supprime les accents et les espaces superflus."""
    texte_sans_accents = "".join(
        c for c in unicodedata.normalize("NFD", texte.strip().lower())
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(texte_sans_accents.split())


def est_admin_interaction(interaction: discord.Interaction) -> bool:
    """Vérifie si l'auteur de l'interaction possède la permission Administrateur."""
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    return interaction.user.guild_permissions.administrator


def analyser_duree_delta(texte_duree: str, defaut_unite: str = "h"):
    """
    Convertit une durée texte (ex: '30m', '2h', '7j', '1d') en timedelta.
    Retourne (timedelta, libelle_affichage). Lève ValueError si invalide.
    """
    brute = (texte_duree or "").strip().lower()
    if not brute:
        raise ValueError("Durée vide")

    if brute.endswith("m"):
        val = int(brute[:-1].strip())
        if val <= 0:
            raise ValueError
        return timedelta(minutes=val), f"{val} min"
    elif brute.endswith("h"):
        val = int(brute[:-1].strip())
        if val <= 0:
            raise ValueError
        return timedelta(hours=val), f"{val}h"
    elif brute.endswith("j") or brute.endswith("d"):
        val = int(brute[:-1].strip())
        if val <= 0:
            raise ValueError
        return timedelta(days=val), f"{val}j"
    else:
        val = int(brute)
        if val <= 0:
            raise ValueError
        if defaut_unite == "m":
            return timedelta(minutes=val), f"{val} min"
        return timedelta(hours=val), f"{val}h"


def formater_temps_restant(expiration):
    if not expiration:
        return "Illimitée"
    if isinstance(expiration, str):
        try:
            expiration = datetime.fromisoformat(expiration)
        except ValueError:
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


# ==========================================
# SAUVEGARDE & CHARGEMENT JSON GLOBAL
# ==========================================

def charger_config_serveurs():
    """Charge la configuration des salons (général, quiz, IA) et l'état IA depuis le JSON."""
    if not os.path.exists(FICHIER_CONFIG):
        return {}, {}, {}, {}
    try:
        with open(FICHIER_CONFIG, "r", encoding="utf-8") as f:
            data = json.load(f)
            salons_messages = {}
            salons_quiz = {}
            salons_ia = {}
            ia_active = {}
            for guild_id_str, val in data.items():
                gid = int(guild_id_str)
                if isinstance(val, int):
                    salons_messages[gid] = val
                elif isinstance(val, dict):
                    if val.get("salon_messages"):
                        salons_messages[gid] = int(val["salon_messages"])
                    if val.get("salon_quiz"):
                        salons_quiz[gid] = int(val["salon_quiz"])
                    if val.get("salon_ia"):
                        salons_ia[gid] = int(val["salon_ia"])
                    ia_active[gid] = bool(val.get("ia_active", True))
            return salons_messages, salons_quiz, salons_ia, ia_active
    except (json.JSONDecodeError, OSError, ValueError):
        return {}, {}, {}, {}


def sauvegarder_config_serveurs(salons_messages_dict, salons_quiz_dict, salons_ia_dict, ia_active_dict):
    """Enregistre la configuration des salons et de l'IA dans le fichier JSON."""
    tous_gids = (
        set(salons_messages_dict.keys())
        | set(salons_quiz_dict.keys())
        | set(salons_ia_dict.keys())
        | set(ia_active_dict.keys())
    )
    data_a_sauver = {}
    for gid in tous_gids:
        data_a_sauver[str(gid)] = {
            "salon_messages": salons_messages_dict.get(gid),
            "salon_quiz": salons_quiz_dict.get(gid),
            "salon_ia": salons_ia_dict.get(gid),
            "ia_active": ia_active_dict.get(gid, True)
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
                    if copie.get("promo_expiration") and isinstance(copie["promo_expiration"], str):
                        copie["promo_expiration"] = datetime.fromisoformat(copie["promo_expiration"])
                    if copie.get("expiration") and isinstance(copie["expiration"], str):
                        copie["expiration"] = datetime.fromisoformat(copie["expiration"])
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
            if isinstance(copie.get("expiration"), datetime):
                copie["expiration"] = copie["expiration"].isoformat()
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
        if isinstance(copie.get("expiration"), datetime):
            copie["expiration"] = copie["expiration"].isoformat()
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

    historique_serialise = {}
    for uid, achats in bot_instance.historique_achats.items():
        liste_achats = []
        for achat in achats:
            copie = dict(achat)
            if isinstance(copie.get("date"), datetime):
                copie["date"] = copie["date"].isoformat()
            liste_achats.append(copie)
        historique_serialise[str(uid)] = liste_achats

    data = {
        "user_money": {str(uid): montant for uid, montant in bot_instance.user_money.items()},
        "user_inventories": {str(uid): inv for uid, inv in bot_instance.user_inventories.items()},
        "historique_achats": historique_serialise,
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
                "type": "chat",
                "expiration": None
            },
            {
                "id": "quete_vocal_base",
                "titre": "🎮 Session Vocale",
                "description": "Rejoindre un salon vocal du serveur.",
                "recompense_or": 100,
                "cooldown_heures": 24,
                "role_mention": None,
                "type": "vocal",
                "expiration": None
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

        quetes_chargees = donnees.get("quetes_list", quetes_par_defaut)
        self.quetes_list = []
        for q in quetes_chargees:
            copie = dict(q)
            if isinstance(copie.get("expiration"), str):
                try:
                    copie["expiration"] = datetime.fromisoformat(copie["expiration"])
                except ValueError:
                    copie["expiration"] = None
            self.quetes_list.append(copie)

        self.quiz_list = donnees.get("quiz_list", quiz_par_defaut)
        for q in self.quiz_list:
            q.setdefault("recompense_or", 50)
        self.cartes_list = donnees.get("cartes_list", cartes_par_defaut)

        self.boutiques_serveurs = charger_boutiques_serveurs()
        (
            self.salons_messages_serveurs,
            self.salons_quiz_serveurs,
            self.salons_ia_serveurs,
            self.ia_active_serveurs
        ) = charger_config_serveurs()

        groq_key = GROQ_API_KEY or os.getenv("GROQ_API_KEY")
        self.groq_client = AsyncGroq(api_key=groq_key) if (AsyncGroq and groq_key) else None

        self.paniers = {}

        self.user_money = {
            int(uid): int(montant)
            for uid, montant in donnees.get("user_money", {}).items()
        }
        self.user_inventories = {
            int(uid): inv
            for uid, inv in donnees.get("user_inventories", {}).items()
        }

        self.historique_achats = {}
        for uid_str, achats in donnees.get("historique_achats", {}).items():
            liste_propre = []
            for achat in achats:
                copie = dict(achat)
                if isinstance(copie.get("date"), str):
                    try:
                        copie["date"] = datetime.fromisoformat(copie["date"])
                    except ValueError:
                        copie["date"] = datetime.now()
                liste_propre.append(copie)
            self.historique_achats[int(uid_str)] = liste_propre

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
        self.quiz_actifs = {}

    def get_boutique(self, guild_id: int) -> list:
        nettoyer_expirations_boutique(self, guild_id)
        if guild_id not in self.boutiques_serveurs:
            self.boutiques_serveurs[guild_id] = []
        return self.boutiques_serveurs[guild_id]

    def get_quetes_actives(self) -> list:
        nettoyer_expirations_quetes(self)
        return self.quetes_list

    def get_panier(self, guild_id: int, user_id: int) -> dict:
        cle = (guild_id, user_id)
        if cle not in self.paniers:
            self.paniers[cle] = {}
        return self.paniers[cle]

    def sauver_config(self):
        sauvegarder_config_serveurs(
            self.salons_messages_serveurs,
            self.salons_quiz_serveurs,
            self.salons_ia_serveurs,
            self.ia_active_serveurs
        )

    async def setup_hook(self):
        self.add_view(PanneauBoutiqueView(self))
        nettoyer_expirations_quetes(self)
        for gid in list(self.boutiques_serveurs.keys()):
            nettoyer_expirations_boutique(self, gid)
        self.verifier_expirations.start()
        await self.tree.sync()
        print("Commandes synchronisées globalement !")

    @tasks.loop(minutes=1)
    async def verifier_expirations(self):
        """Vérifie chaque minute les rôles temporaires, promotions, articles boutique et quêtes expirées."""
        maintenant = datetime.now()

        # 1. Rôles temporaires expirés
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

        # 2. Quêtes expirées
        quetes_modifiees = nettoyer_expirations_quetes(self)
        if quetes_modifiees:
            sauvegarder_donnees_globales(self)

        # 3. Articles boutique et promotions expirées
        boutique_modifiee = False
        for gid in list(self.boutiques_serveurs.keys()):
            if nettoyer_expirations_boutique(self, gid):
                boutique_modifiee = True

        for articles in self.boutiques_serveurs.values():
            for article in articles:
                exp_promo = article.get("promo_expiration")
                if article.get("promo_pourcent", 0) > 0 and exp_promo and maintenant >= exp_promo:
                    article["promo_pourcent"] = 0
                    article["promo_expiration"] = None
                    boutique_modifiee = True

        if boutique_modifiee:
            sauvegarder_boutiques_serveurs(self.boutiques_serveurs)

    @verifier_expirations.before_loop
    async def before_verifier_expirations(self):
        await self.wait_until_ready()


# ==========================================
# UTILITAIRES DE CALCUL, EXPIRATIONS & QUÊTES
# ==========================================

def nettoyer_expirations_quetes(bot_instance) -> bool:
    """Supprime les quêtes dont la date d'expiration est dépassée."""
    maintenant = datetime.now()
    actives = []
    supprimees = False
    for q in bot_instance.quetes_list:
        exp = q.get("expiration")
        if isinstance(exp, str):
            try:
                exp = datetime.fromisoformat(exp)
                q["expiration"] = exp
            except ValueError:
                exp = None
        if isinstance(exp, datetime) and maintenant >= exp:
            supprimees = True
        else:
            actives.append(q)
    if supprimees:
        bot_instance.quetes_list = actives
    return supprimees


def nettoyer_expirations_boutique(bot_instance, guild_id: int) -> bool:
    """Supprime les articles de boutique dont la date d'expiration est dépassée."""
    articles = bot_instance.boutiques_serveurs.get(guild_id, [])
    if not articles:
        return False
    maintenant = datetime.now()
    restants = []
    supprimes = False
    for art in articles:
        exp = art.get("expiration")
        if isinstance(exp, str):
            try:
                exp = datetime.fromisoformat(exp)
                art["expiration"] = exp
            except ValueError:
                exp = None
        if isinstance(exp, datetime) and maintenant >= exp:
            supprimes = True
        else:
            restants.append(art)
    if supprimes:
        bot_instance.boutiques_serveurs[guild_id] = restants
    return supprimes


def verifier_promo_article(article, boutiques_dict=None):
    exp = article.get("promo_expiration")
    if isinstance(exp, str):
        try:
            exp = datetime.fromisoformat(exp)
            article["promo_expiration"] = exp
        except ValueError:
            exp = None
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


def est_quete_validee(bot_instance, user_id, quete):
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


def construire_ticket_embed(guild: discord.Guild, user: discord.Member, lignes_ticket: list, total_paye: int, nouveau_solde: int, details_livraison: list) -> discord.Embed:
    """Construit un ticket de caisse détaillé façon magasin à envoyer en MP."""
    num_commande = f"CMD-{uuid.uuid4().hex[:8].upper()}"
    maintenant_str = datetime.now().strftime("%d/%m/%Y à %H:%M")

    embed = discord.Embed(
        title="🧾 Ticket de caisse • Commande validée",
        description=(
            f"**Boutique :** {guild.name}\n"
            f"**Client :** {user.mention}\n"
            f"**N° de ticket :** `{num_commande}`\n"
            f"**Date :** {maintenant_str}\n"
            "━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=discord.Color.gold()
    )

    embed.add_field(
        name="🛍️ Articles achetés",
        value="\n".join(lignes_ticket) if lignes_ticket else "• Aucun article",
        inline=False
    )

    embed.add_field(
        name="📦 Livraison & effets",
        value="\n".join(f"• {d}" for d in details_livraison) if details_livraison else "• Livraison effectuée",
        inline=False
    )

    embed.add_field(name="💳 Total payé", value=f"**🪙 {total_paye} or**", inline=True)
    embed.add_field(name="💰 Nouveau solde", value=f"**🪙 {nouveau_solde} or**", inline=True)
    embed.set_footer(text=f"Remboursement possible sous {DELAI_REMBOURSEMENT_HEURES}h via /solde.")
    return embed


def get_achats_remboursables(bot_instance, user_id: int, guild_id: int = None) -> list:
    """Retourne les achats du membre encore dans le délai de remboursement."""
    limite = datetime.now() - timedelta(hours=DELAI_REMBOURSEMENT_HEURES)
    achats = bot_instance.historique_achats.get(user_id, [])
    eligibles = []
    for achat in achats:
        date_achat = achat.get("date")
        if isinstance(date_achat, datetime) and date_achat >= limite:
            if guild_id is None or achat.get("guild_id") == guild_id:
                eligibles.append(achat)
    return eligibles


# ==========================================
# MODALS & SÉLECTEURS TOUT-EN-UN POUR /configuration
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
                label="Durée du rôle (30m, 2h, 7j)",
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

        self.expiration_article_input = discord.ui.TextInput(
            label="Expire dans (30m, 2h, 7j • vide = jamais)",
            placeholder="Laisse vide pour un article permanent",
            required=False,
            max_length=15
        )
        self.add_item(self.expiration_article_input)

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
            try:
                delta_role, duree_affichage = analyser_duree_delta(self.duree_input.value, defaut_unite="h")
                duree_totale_minutes = max(1, int(delta_role.total_seconds() // 60))
            except ValueError:
                await interaction.response.send_message(
                    "❌ Format de durée de rôle invalide. Utilise par exemple `30m`, `2h` ou `7j`.",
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

        expiration_article = None
        txt_exp_article = "jamais (permanent)"
        if self.expiration_article_input.value.strip():
            try:
                delta_exp, lib_exp = analyser_duree_delta(self.expiration_article_input.value, defaut_unite="h")
                expiration_article = datetime.now() + delta_exp
                txt_exp_article = f"dans **{lib_exp}**"
            except ValueError:
                await interaction.response.send_message(
                    "❌ Format d'expiration de l'article invalide. Utilise par exemple `30m`, `2h` ou `7j` (ou laisse vide).",
                    ephemeral=True
                )
                return

        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        boutique_serveur.append({
            "nom": self.nom.value.strip(),
            "description": self.description.value.strip(),
            "prix": prix_val,
            "promo_pourcent": 0,
            "promo_expiration": None,
            "expiration": expiration_article,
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
            f"**Type :** {resume_map[self.type_recompense]}\n"
            f"**Expiration boutique :** {txt_exp_article}",
            ephemeral=True
        )


class ConfigRoleArticleSelect(discord.ui.RoleSelect):
    def __init__(self, bot_instance, guild_id: int, type_recompense: str):
        super().__init__(placeholder="🎭 Sélectionne le rôle à attribuer...", min_values=1, max_values=1)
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
            discord.SelectOption(label="Rôle illimité", description="Attribue un rôle de façon permanente", value="role_illimite", emoji="♾️"),
            discord.SelectOption(label="Rôle limité", description="Attribue un rôle pour une durée définie", value="role_limite", emoji="⏳"),
            discord.SelectOption(label="Objet virtuel", description="Ajoute un objet dans l'inventaire", value="objet", emoji="🎒"),
            discord.SelectOption(label="Argent bonus", description="Donne un coffre de pièces d'or", value="or", emoji="💰")
        ]
        super().__init__(placeholder="Choisis le type d'article à créer...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        type_choisi = self.values[0]
        if type_choisi in ["role_illimite", "role_limite"]:
            libelle = "illimité" if type_choisi == "role_illimite" else "limité"
            await interaction.response.send_message(
                f"🎭 Choisis maintenant le rôle **{libelle}** à associer :",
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


class ConfigPromoBoutiqueModal(discord.ui.Modal, title="🔥 Appliquer une promotion boutique"):
    numero = discord.ui.TextInput(label="Numéro de l'article (1, 2, 3...)", placeholder="Ex: 1", max_length=5)
    reduction = discord.ui.TextInput(label="Réduction en % (0 pour annuler)", placeholder="Ex: 50", max_length=3)
    duree = discord.ui.TextInput(label="Durée (30m, 2h, 7j • vide = illimitée)", required=False, max_length=15)

    def __init__(self, bot_instance, guild_id: int):
        super().__init__()
        self.bot_instance = bot_instance
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        try:
            idx = int(self.numero.value.strip()) - 1
            pct = int(self.reduction.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ Numéro ou pourcentage invalide.", ephemeral=True)
            return

        if not (0 <= idx < len(boutique_serveur)):
            await interaction.response.send_message("❌ Numéro d'article introuvable.", ephemeral=True)
            return
        if not (0 <= pct <= 100):
            await interaction.response.send_message("❌ La réduction doit être entre 0 et 100%.", ephemeral=True)
            return

        article = boutique_serveur[idx]
        if pct == 0:
            article["promo_pourcent"] = 0
            article["promo_expiration"] = None
            sauvegarder_boutiques_serveurs(self.bot_instance.boutiques_serveurs)
            await interaction.response.send_message(f"🔄 Promo retirée sur **{article['nom']}**.", ephemeral=True)
            return

        expiration = None
        txt_duree = "durée illimitée"
        if self.duree.value.strip():
            try:
                delta_promo, lib_promo = analyser_duree_delta(self.duree.value, defaut_unite="h")
                expiration = datetime.now() + delta_promo
                txt_duree = lib_promo
            except ValueError:
                await interaction.response.send_message("❌ Format de durée invalide (ex: `30m`, `2h`, `7j`).", ephemeral=True)
                return

        article["promo_pourcent"] = pct
        article["promo_expiration"] = expiration
        sauvegarder_boutiques_serveurs(self.bot_instance.boutiques_serveurs)
        prix_final = calculer_prix_final(article, self.bot_instance.boutiques_serveurs)
        await interaction.response.send_message(
            f"🔥 Promo **-{pct}%** appliquée sur **{article['nom']}** ({txt_duree}) ➔ **{prix_final} or** !",
            ephemeral=True
        )


class ConfigSupprimerArticleModal(discord.ui.Modal, title="🗑️ Supprimer un article boutique"):
    numero = discord.ui.TextInput(label="Numéro de l'article à supprimer", placeholder="Ex: 1", max_length=5)

    def __init__(self, bot_instance, guild_id: int):
        super().__init__()
        self.bot_instance = bot_instance
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        try:
            idx = int(self.numero.value.strip()) - 1
        except ValueError:
            await interaction.response.send_message("❌ Numéro invalide.", ephemeral=True)
            return

        if 0 <= idx < len(boutique_serveur):
            art = boutique_serveur.pop(idx)
            sauvegarder_boutiques_serveurs(self.bot_instance.boutiques_serveurs)
            await interaction.response.send_message(f"🗑️ Article **{art['nom']}** supprimé de la boutique.", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Numéro d'article introuvable.", ephemeral=True)


class ConfigAjouterQueteModal(discord.ui.Modal, title="🌟 Ajouter une quête"):
    titre = discord.ui.TextInput(label="Titre de la quête", placeholder="Ex: 💬 Bavard du jour", max_length=80)
    description = discord.ui.TextInput(label="Objectif / Description", max_length=200)
    recompense_or = discord.ui.TextInput(label="Récompense en or", placeholder="Ex: 75", max_length=10)
    type_quete = discord.ui.TextInput(label="Type (chat 5 ou vocal)", placeholder="Ex: chat 5 ou vocal", default="chat 5", max_length=20)
    expiration_input = discord.ui.TextInput(
        label="Expire dans (30m, 2h, 7j • vide = jamais)",
        placeholder="Laisse vide pour une quête permanente",
        required=False,
        max_length=15
    )

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        morceaux = self.type_quete.value.strip().lower().split()
        type_clean = morceaux[0] if morceaux else "chat"
        if type_clean not in ["chat", "vocal"]:
            await interaction.response.send_message("❌ Le type doit commencer par `chat` ou `vocal`.", ephemeral=True)
            return

        obj_msg = 5
        if len(morceaux) > 1:
            try:
                obj_msg = max(1, int(morceaux[1]))
            except ValueError:
                obj_msg = 5

        try:
            gain = int(self.recompense_or.value.strip())
            if gain <= 0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("❌ La récompense doit être un nombre supérieur à 0.", ephemeral=True)
            return

        expiration_quete = None
        txt_exp = "jamais (permanente)"
        if self.expiration_input.value.strip():
            try:
                delta_q, lib_q = analyser_duree_delta(self.expiration_input.value, defaut_unite="h")
                expiration_quete = datetime.now() + delta_q
                txt_exp = f"dans **{lib_q}**"
            except ValueError:
                await interaction.response.send_message(
                    "❌ Durée d'expiration invalide. Utilise par exemple `30m`, `2h`, `24h` ou `7j` (ou laisse vide).",
                    ephemeral=True
                )
                return

        self.bot_instance.quetes_list.append({
            "id": str(uuid.uuid4())[:8],
            "titre": self.titre.value.strip(),
            "description": self.description.value.strip(),
            "recompense_or": gain,
            "objectif_messages": obj_msg,
            "cooldown_heures": 24,
            "role_mention": None,
            "type": type_clean,
            "expiration": expiration_quete
        })
        sauvegarder_donnees_globales(self.bot_instance)

        await interaction.response.send_message(
            f"✅ Quête **#{len(self.bot_instance.quetes_list)} - {self.titre.value.strip()}** ({type_clean}, +{gain} or) ajoutée !\n"
            f"**Expiration :** {txt_exp}",
            ephemeral=True
        )


class ConfigSupprimerQueteModal(discord.ui.Modal, title="🗑️ Supprimer une quête"):
    numero = discord.ui.TextInput(label="Numéro de la quête à supprimer", placeholder="Ex: 1", max_length=5)

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        quetes_actives = self.bot_instance.get_quetes_actives()
        try:
            idx = int(self.numero.value.strip()) - 1
        except ValueError:
            await interaction.response.send_message("❌ Numéro invalide.", ephemeral=True)
            return

        if 0 <= idx < len(quetes_actives):
            q = quetes_actives.pop(idx)
            sauvegarder_donnees_globales(self.bot_instance)
            await interaction.response.send_message(f"🗑️ Quête **#{idx + 1} - {q['titre']}** supprimée !", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Numéro de quête introuvable.", ephemeral=True)


class ConfigAjouterQuizModal(discord.ui.Modal, title="🧠 Ajouter une question de quiz"):
    question = discord.ui.TextInput(label="Question du quiz", placeholder="Ex: Quelle est la capitale du Togo ?", max_length=250)
    bonne_reponse = discord.ui.TextInput(label="Bonne réponse attendue dans le chat", placeholder="Ex: Lomé", max_length=100)
    recompense_or = discord.ui.TextInput(label="Récompense en or", placeholder="Ex: 100", default="50", max_length=10)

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
            await interaction.response.send_message("❌ La récompense doit être un nombre supérieur à 0.", ephemeral=True)
            return

        self.bot_instance.quiz_list.append({
            "question": q_clean,
            "reponse": rep_clean,
            "recompense_or": gain
        })
        sauvegarder_donnees_globales(self.bot_instance)

        await interaction.response.send_message(
            f"✅ Quiz ajouté (Numéro **#{len(self.bot_instance.quiz_list)}**) !\n"
            f"**Question :** {q_clean}\n"
            f"**Réponse attendue :** `{rep_clean}`\n"
            f"**Récompense :** 🪙 **{gain} pièces d'or**",
            ephemeral=True
        )


class ConfigSupprimerQuizModal(discord.ui.Modal, title="🗑️ Supprimer un quiz"):
    numero_input = discord.ui.TextInput(label="Numéro du quiz à supprimer", placeholder="Ex: 1", max_length=5)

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


class ConfigAjouterCarteModal(discord.ui.Modal, title="🃏 Ajouter une carte à collectionner"):
    nom = discord.ui.TextInput(label="Nom de la carte", placeholder="Ex: Tortank", max_length=80)
    rarete = discord.ui.TextInput(label="Rareté", placeholder="Ex: Commun, Rare, Épique, Légendaire", max_length=30)
    description = discord.ui.TextInput(label="Description", style=discord.TextStyle.paragraph, max_length=200)

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        nom_clean = self.nom.value.strip()
        rarete_clean = self.rarete.value.strip().capitalize()
        desc_clean = self.description.value.strip()

        await interaction.response.send_message(
            f"🖼️ Envoie maintenant l'image de la carte **{nom_clean}** depuis ta galerie dans ce salon (dans les **60 secondes**) !",
            ephemeral=True
        )

        def check_image(msg: discord.Message):
            if msg.author.id != interaction.user.id or msg.channel.id != interaction.channel.id:
                return False
            for att in msg.attachments:
                if att.content_type and att.content_type.startswith("image/"):
                    return True
            return False

        try:
            msg_image = await self.bot_instance.wait_for("message", timeout=60.0, check=check_image)
        except TimeoutError:
            await interaction.followup.send("⏳ Temps écoulé : aucune image reçue. Carte non ajoutée.", ephemeral=True)
            return

        attachment = next(
            att for att in msg_image.attachments
            if att.content_type and att.content_type.startswith("image/")
        )
        extension = os.path.splitext(attachment.filename or "carte.png")[1].lower()
        if extension not in [".png", ".jpg", ".jpeg", ".webp", ".gif"]:
            extension = ".png"

        nom_fichier = f"{uuid.uuid4().hex[:10]}{extension}"
        chemin_local = os.path.join(DOSSIER_CARTES, nom_fichier)
        await attachment.save(chemin_local)

        self.bot_instance.cartes_list.append({
            "nom": nom_clean,
            "rarete": rarete_clean,
            "description": desc_clean,
            "image_fichier": chemin_local
        })
        sauvegarder_donnees_globales(self.bot_instance)

        try:
            await msg_image.delete()
        except (discord.Forbidden, discord.HTTPException):
            pass

        await interaction.followup.send(
            f"🃏 Carte **{nom_clean}** ({rarete_clean}) ajoutée avec son image !",
            ephemeral=True
        )


class ConfigGererOrModal(discord.ui.Modal):
    def __init__(self, bot_instance, mode: str):
        titres = {
            "donner": "💰 Donner des pièces d'or",
            "retirer": "➖ Retirer des pièces d'or",
            "definir": "⚙️ Fixer exactement le solde d'or"
        }
        super().__init__(title=titres.get(mode, "💰 Gérer l'or"))
        self.bot_instance = bot_instance
        self.mode = mode

        self.user_id_input = discord.ui.TextInput(
            label="ID Discord du membre (clic droit > Copier ID)",
            placeholder="Ex: 123456789012345678",
            max_length=25
        )
        self.montant_input = discord.ui.TextInput(
            label="Montant en pièces d'or",
            placeholder="Ex: 100",
            max_length=10
        )
        self.add_item(self.user_id_input)
        self.add_item(self.montant_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            uid = int(self.user_id_input.value.strip())
            montant = int(self.montant_input.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ ID Discord ou montant invalide.", ephemeral=True)
            return

        if self.mode == "donner":
            if montant <= 0:
                await interaction.response.send_message("❌ Le montant doit être supérieur à 0.", ephemeral=True)
                return
            self.bot_instance.user_money[uid] = self.bot_instance.user_money.get(uid, 0) + montant
        elif self.mode == "retirer":
            if montant <= 0:
                await interaction.response.send_message("❌ Le montant doit être supérieur à 0.", ephemeral=True)
                return
            self.bot_instance.user_money[uid] = max(0, self.bot_instance.user_money.get(uid, 0) - montant)
        elif self.mode == "definir":
            if montant < 0:
                await interaction.response.send_message("❌ Le montant ne peut pas être négatif.", ephemeral=True)
                return
            self.bot_instance.user_money[uid] = montant

        sauvegarder_donnees_globales(self.bot_instance)
        nouveau_solde = self.bot_instance.user_money[uid]
        await interaction.response.send_message(
            f"✅ Solde de `<@{uid}>` mis à jour : **{nouveau_solde} pièces d'or**.",
            ephemeral=True
        )


# ==========================================
# VUE INTERACTIVE TOUT-EN-UN (/configuration)
# ==========================================

def generer_embed_configuration(bot_instance, guild: discord.Guild, onglet: str = "salons") -> discord.Embed:
    salon_actuel_id = bot_instance.salons_messages_serveurs.get(guild.id)
    salon_actuel = guild.get_channel(salon_actuel_id) if salon_actuel_id else None
    etat_salon = salon_actuel.mention if salon_actuel else "*Salon actif ou système*"

    salon_quiz_id = bot_instance.salons_quiz_serveurs.get(guild.id)
    salon_quiz = guild.get_channel(salon_quiz_id) if salon_quiz_id else None
    etat_salon_quiz = salon_quiz.mention if salon_quiz else "*Salon où `/quiz` est tapé*"

    salon_ia_id = bot_instance.salons_ia_serveurs.get(guild.id)
    salon_ia = guild.get_channel(salon_ia_id) if salon_ia_id else None
    etat_salon_ia = salon_ia.mention if salon_ia else "*Tous les salons (quand @mentionné)*"

    ia_on = bot_instance.ia_active_serveurs.get(guild.id, True)
    statut_cle_ia = "✅ Clé Groq connectée" if bot_instance.groq_client else "⚠️ `GROQ_API_KEY` manquante dans l'environnement"
    statut_ia = f"{'🟢 Activée' if ia_on else '🔴 Désactivée'} ({statut_cle_ia})"

    boutique_srv = bot_instance.get_boutique(guild.id)
    quetes_actives = bot_instance.get_quetes_actives()

    if onglet == "boutique":
        embed = discord.Embed(
            title="⚙️ Configuration • 🛒 Gestion de la Boutique",
            description=(
                f"**Articles actifs :** {len(boutique_srv)}\n"
                "Utilise les boutons ci-dessous pour poster le panneau, ajouter un article (permanent ou temporaire), lancer une promo ou supprimer un article."
            ),
            color=discord.Color.purple()
        )
        for idx, art in enumerate(boutique_srv[:15], start=1):
            pf = calculer_prix_final(art, bot_instance.boutiques_serveurs)
            promo_txt = f" 🔥 -{art['promo_pourcent']}%" if art.get("promo_pourcent", 0) > 0 else ""
            exp_txt = f" • ⏳ Expire dans {formater_temps_restant(art.get('expiration'))}" if art.get("expiration") else ""
            embed.add_field(
                name=f"#{idx} — {art['nom']}",
                value=f"🪙 **{pf} or**{promo_txt}{exp_txt} • {art['description'][:75]}",
                inline=False
            )
        return embed

    if onglet == "quetes":
        embed = discord.Embed(
            title="⚙️ Configuration • 🌟 Gestion des Quêtes",
            description=f"**Quêtes actives :** {len(quetes_actives)}\nAjoute (avec expiration optionnelle) ou supprime des quêtes.",
            color=discord.Color.gold()
        )
        for idx, q in enumerate(quetes_actives[:15], start=1):
            exp_txt = f" • ⏳ Expire dans {formater_temps_restant(q.get('expiration'))}" if q.get("expiration") else " • ♾️ Permanente"
            embed.add_field(
                name=f"#{idx} — {q['titre']} (+{q['recompense_or']} or)",
                value=f"Type : `{q.get('type', 'chat').upper()}`{exp_txt} • {q['description'][:80]}",
                inline=False
            )
        return embed

    if onglet == "quiz":
        embed = discord.Embed(
            title="⚙️ Configuration • 🧠 Gestion des Quiz",
            description=(
                f"**Salon dédié aux quiz :** {etat_salon_quiz}\n"
                f"**Quiz enregistrés :** {len(bot_instance.quiz_list)}"
            ),
            color=discord.Color.blue()
        )
        for idx, q in enumerate(bot_instance.quiz_list[:15], start=1):
            embed.add_field(
                name=f"Quiz #{idx} — 🪙 {q.get('recompense_or', 50)} or",
                value=f"**Q :** {q['question']}\n**R :** `{q['reponse']}`",
                inline=False
            )
        return embed

    if onglet == "economie":
        embed = discord.Embed(
            title="⚙️ Configuration • 💰 Économie & Cartes",
            description=(
                f"**Cartes enregistrées :** {len(bot_instance.cartes_list)}\n"
                "Gère l'or des membres (donner, retirer, fixer) ou ajoute de nouvelles cartes avec une image depuis ta galerie."
            ),
            color=discord.Color.green()
        )
        return embed

    return discord.Embed(
        title="⚙️ Configuration complète de marcobot • 📢 Salons & IA",
        description=(
            f"**Salon des messages :** {etat_salon}\n"
            f"**Salon dédié aux quiz :** {etat_salon_quiz}\n"
            f"**Salon dédié à l'IA :** {etat_salon_ia}\n"
            f"**Intelligence Artificielle (Groq) :** {statut_ia}\n\n"
            "Choisis un onglet dans le menu du haut ou règle tes salons ci-dessous."
        ),
        color=discord.Color.blurple()
    )


class ConfigOngletSelect(discord.ui.Select):
    def __init__(self, current_tab: str):
        options = [
            discord.SelectOption(label="📢 Salons & IA", description="Configurer les salons généraux, quiz et l'IA", value="salons", default=(current_tab == "salons")),
            discord.SelectOption(label="🛒 Boutique", description="Panneau, ajouter, promo ou supprimer des articles", value="boutique", default=(current_tab == "boutique")),
            discord.SelectOption(label="🌟 Quêtes", description="Ajouter ou supprimer des quêtes", value="quetes", default=(current_tab == "quetes")),
            discord.SelectOption(label="🧠 Quiz", description="Ajouter, lister ou supprimer des quiz", value="quiz", default=(current_tab == "quiz")),
            discord.SelectOption(label="💰 Économie & Cartes", description="Donner/retirer/fixer l'or et ajouter des cartes", value="economie", default=(current_tab == "economie")),
        ]
        super().__init__(placeholder="📂 Choisis une catégorie à configurer...", min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        nouvel_onglet = self.values[0]
        nouvelle_vue = ConfigurationView(self.view.bot_instance, onglet=nouvel_onglet)
        embed = generer_embed_configuration(self.view.bot_instance, interaction.guild, onglet=nouvel_onglet)
        await interaction.response.edit_message(embed=embed, view=nouvelle_vue)


class SalonBotSelect(discord.ui.ChannelSelect):
    def __init__(self, bot_instance):
        super().__init__(
            placeholder="📢 Salon général des messages du bot...",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=1
        )
        self.bot_instance = bot_instance

    async def callback(self, interaction: discord.Interaction):
        self.bot_instance.salons_messages_serveurs[interaction.guild.id] = self.values[0].id
        self.bot_instance.sauver_config()
        embed = generer_embed_configuration(self.bot_instance, interaction.guild, onglet="salons")
        await interaction.response.edit_message(embed=embed, view=self.view)


class SalonQuizSelect(discord.ui.ChannelSelect):
    def __init__(self, bot_instance):
        super().__init__(
            placeholder="🧠 Salon spécifique dédié aux quiz...",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=2
        )
        self.bot_instance = bot_instance

    async def callback(self, interaction: discord.Interaction):
        self.bot_instance.salons_quiz_serveurs[interaction.guild.id] = self.values[0].id
        self.bot_instance.sauver_config()
        embed = generer_embed_configuration(self.bot_instance, interaction.guild, onglet="salons")
        await interaction.response.edit_message(embed=embed, view=self.view)


class SalonIASelect(discord.ui.ChannelSelect):
    def __init__(self, bot_instance):
        super().__init__(
            placeholder="🤖 Salon dédié à l'IA (optionnel)...",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=3
        )
        self.bot_instance = bot_instance

    async def callback(self, interaction: discord.Interaction):
        self.bot_instance.salons_ia_serveurs[interaction.guild.id] = self.values[0].id
        self.bot_instance.sauver_config()
        embed = generer_embed_configuration(self.bot_instance, interaction.guild, onglet="salons")
        await interaction.response.edit_message(embed=embed, view=self.view)


class ConfigurationView(discord.ui.View):
    def __init__(self, bot_instance, onglet: str = "salons"):
        super().__init__(timeout=240.0)
        self.bot_instance = bot_instance
        self.onglet = onglet

        self.add_item(ConfigOngletSelect(onglet))

        if onglet == "salons":
            self.add_item(SalonBotSelect(bot_instance))
            self.add_item(SalonQuizSelect(bot_instance))
            self.add_item(SalonIASelect(bot_instance))

            btn_toggle_ia = discord.ui.Button(label="🤖 Activer / Couper l'IA", style=discord.ButtonStyle.blurple, row=4)
            btn_toggle_ia.callback = self.toggle_ia
            self.add_item(btn_toggle_ia)

            btn_reset = discord.ui.Button(label="🔄 Reset Salons", style=discord.ButtonStyle.secondary, row=4)
            btn_reset.callback = self.reset_salons
            self.add_item(btn_reset)

        elif onglet == "boutique":
            b1 = discord.ui.Button(label="🏪 Poster Panneau Boutique", style=discord.ButtonStyle.blurple, row=1)
            b1.callback = self.poster_panneau_boutique
            self.add_item(b1)

            b2 = discord.ui.Button(label="➕ Ajouter Article", style=discord.ButtonStyle.green, row=1)
            b2.callback = self.ajouter_article
            self.add_item(b2)

            b3 = discord.ui.Button(label="🔥 Promo Article", style=discord.ButtonStyle.secondary, row=2)
            b3.callback = self.promo_article
            self.add_item(b3)

            b4 = discord.ui.Button(label="🗑️ Supprimer Article", style=discord.ButtonStyle.red, row=2)
            b4.callback = self.supprimer_article
            self.add_item(b4)

        elif onglet == "quetes":
            b1 = discord.ui.Button(label="➕ Ajouter Quête", style=discord.ButtonStyle.green, row=1)
            b1.callback = self.ajouter_quete
            self.add_item(b1)

            b2 = discord.ui.Button(label="🗑️ Supprimer Quête", style=discord.ButtonStyle.red, row=1)
            b2.callback = self.supprimer_quete
            self.add_item(b2)

        elif onglet == "quiz":
            b1 = discord.ui.Button(label="➕ Ajouter Quiz", style=discord.ButtonStyle.green, row=1)
            b1.callback = self.ajouter_quiz
            self.add_item(b1)

            b2 = discord.ui.Button(label="📋 Liste complète Quiz", style=discord.ButtonStyle.blurple, row=1)
            b2.callback = self.lister_quiz
            self.add_item(b2)

            b3 = discord.ui.Button(label="🗑️ Supprimer Quiz", style=discord.ButtonStyle.red, row=1)
            b3.callback = self.supprimer_quiz
            self.add_item(b3)

        elif onglet == "economie":
            b1 = discord.ui.Button(label="💰 Donner Or", style=discord.ButtonStyle.green, row=1)
            b1.callback = self.donner_or
            self.add_item(b1)

            b2 = discord.ui.Button(label="➖ Retirer Or", style=discord.ButtonStyle.red, row=1)
            b2.callback = self.retirer_or
            self.add_item(b2)

            b3 = discord.ui.Button(label="⚙️ Fixer Or", style=discord.ButtonStyle.secondary, row=1)
            b3.callback = self.definir_or
            self.add_item(b3)

            b4 = discord.ui.Button(label="🃏 Ajouter Carte", style=discord.ButtonStyle.blurple, row=2)
            b4.callback = self.ajouter_carte
            self.add_item(b4)

    async def toggle_ia(self, interaction: discord.Interaction):
        gid = interaction.guild.id
        etat_actuel = self.bot_instance.ia_active_serveurs.get(gid, True)
        self.bot_instance.ia_active_serveurs[gid] = not etat_actuel
        self.bot_instance.sauver_config()
        embed = generer_embed_configuration(self.bot_instance, interaction.guild, onglet="salons")
        await interaction.response.edit_message(embed=embed, view=self)

    async def reset_salons(self, interaction: discord.Interaction):
        gid = interaction.guild.id
        self.bot_instance.salons_messages_serveurs.pop(gid, None)
        self.bot_instance.salons_quiz_serveurs.pop(gid, None)
        self.bot_instance.salons_ia_serveurs.pop(gid, None)
        self.bot_instance.sauver_config()
        embed = generer_embed_configuration(self.bot_instance, interaction.guild, onglet="salons")
        await interaction.response.edit_message(embed=embed, view=self)

    async def poster_panneau_boutique(self, interaction: discord.Interaction):
        boutique_serveur = self.bot_instance.get_boutique(interaction.guild.id)
        embed = discord.Embed(
            title="🏪 Bienvenue dans la boutique officielle",
            description="Ajoute des articles dans ton panier puis valide ta commande pour obtenir des rôles, coffres d'or et objets collectors !\n\nAppuie sur **🛒 Ouvrir la Boutique** ci-dessous.",
            color=discord.Color.gold()
        )
        await interaction.channel.send(embed=embed, view=PanneauBoutiqueView(self.bot_instance))
        info_vide = "\n⚠️ Ta boutique est vide : ajoute des articles avec **➕ Ajouter Article** !" if not boutique_serveur else ""
        await interaction.response.send_message(f"✅ Panneau permanent installé dans ce salon !{info_vide}", ephemeral=True)

    async def ajouter_article(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            "🛒 Quel type d'article veux-tu ajouter à la boutique ?",
            view=ConfigTypeArticleView(self.bot_instance, interaction.guild.id),
            ephemeral=True
        )

    async def promo_article(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigPromoBoutiqueModal(self.bot_instance, interaction.guild.id))

    async def supprimer_article(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigSupprimerArticleModal(self.bot_instance, interaction.guild.id))

    async def ajouter_quete(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigAjouterQueteModal(self.bot_instance))

    async def supprimer_quete(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigSupprimerQueteModal(self.bot_instance))

    async def ajouter_quiz(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigAjouterQuizModal(self.bot_instance))

    async def lister_quiz(self, interaction: discord.Interaction):
        if not self.bot_instance.quiz_list:
            await interaction.response.send_message("📭 Aucun quiz enregistré.", ephemeral=True)
            return
        embed = discord.Embed(title=f"🧠 Liste des Quiz ({len(self.bot_instance.quiz_list)})", color=discord.Color.blue())
        for idx, q in enumerate(self.bot_instance.quiz_list[:25], start=1):
            embed.add_field(
                name=f"Quiz #{idx} — 🪙 {q.get('recompense_or', 50)} or",
                value=f"**Q :** {q['question']}\n**R :** `{q['reponse']}`",
                inline=False
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def supprimer_quiz(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigSupprimerQuizModal(self.bot_instance))

    async def donner_or(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigGererOrModal(self.bot_instance, "donner"))

    async def retirer_or(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigGererOrModal(self.bot_instance, "retirer"))

    async def definir_or(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigGererOrModal(self.bot_instance, "definir"))

    async def ajouter_carte(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ConfigAjouterCarteModal(self.bot_instance))


# ==========================================
# VUES DE LA BOUTIQUE & PANIER FAÇON AMAZON + TICKET MP
# ==========================================

def trouver_article_par_nom(boutique_serveur: list, nom_article: str):
    for art in boutique_serveur:
        if art["nom"] == nom_article:
            return art
    return None


def construire_embeds_boutique_et_panier(bot_instance, guild: discord.Guild, user: discord.Member):
    boutique_serveur = bot_instance.get_boutique(guild.id)
    panier = bot_instance.get_panier(guild.id, user.id)
    solde_user = bot_instance.user_money.get(user.id, 0)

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
            value="Aucun article disponible pour le moment.\n*(Les admins peuvent en ajouter via `/configuration`)*",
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

            exp_art = article.get("expiration")
            if exp_art:
                badge_recompense += f"\n⌛ **Expire dans :** {formater_temps_restant(exp_art)}"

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

    embed_panier = discord.Embed(title=f"🛍️ Ton Panier — {user.display_name}", color=discord.Color.gold())

    total_panier = 0
    total_articles = 0
    lignes_panier = []

    for nom_art in list(panier.keys()):
        if not trouver_article_par_nom(boutique_serveur, nom_art):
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
        options = [
            discord.SelectOption(
                label=f"-1 • {nom_art} (actuellement x{qte})"[:100],
                description="Retire 1 exemplaire de cet article de ton panier",
                value=str(idx),
                emoji="➖"
            )
            for idx, (nom_art, qte) in enumerate(list(panier.items())[:25])
        ]
        super().__init__(placeholder="Choisis l'article à retirer (-1 exemplaire)...", min_values=1, max_values=1, options=options)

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
            msg_info = f"➖ 1 exemplaire de **{nom_art}** retiré (reste **x{panier[nom_art]}**)."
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
            emoji_map = {"role_illimite": "♾️", "role_limite": "⏳", "or": "💰", "objet": "🎒"}
            emoji = emoji_map.get(article.get("type_recompense", "objet"), "🛒")
            desc_courte = article["description"][:95] + "..." if len(article["description"]) > 95 else article["description"]
            label_option = f"+ Ajouter #{index + 1} • {article['nom']} ({prix_final} or{tag_promo})"

            options.append(discord.SelectOption(label=label_option[:100], description=desc_courte, value=str(index), emoji=emoji))

        super().__init__(placeholder="➕ Choisis un article à ajouter au panier...", min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        index = int(self.values[0])
        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        if not (0 <= index < len(boutique_serveur)):
            await interaction.response.send_message("❌ Cet article a expiré ou n'est plus disponible.", ephemeral=True)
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
        if bot_instance.get_boutique(guild_id):
            self.add_item(AjouterAuPanierSelect(bot_instance, guild_id))

    @discord.ui.button(label="✅ Valider mon panier", style=discord.ButtonStyle.green, row=1)
    async def btn_valider_panier(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        panier = self.bot_instance.get_panier(self.guild_id, interaction.user.id)
        if not panier:
            await interaction.response.send_message("🛍️ Ton panier est vide !", ephemeral=True)
            return

        boutique_serveur = self.bot_instance.get_boutique(self.guild_id)
        total_a_payer = 0
        items_a_livrer = []
        lignes_ticket = []

        for nom_art, qte in panier.items():
            art = trouver_article_par_nom(boutique_serveur, nom_art)
            if art and qte > 0:
                prix_unitaire = calculer_prix_final(art, self.bot_instance.boutiques_serveurs)
                sous_total = prix_unitaire * qte
                total_a_payer += sous_total
                items_a_livrer.append((art, qte, prix_unitaire))
                lignes_ticket.append(f"• **x{qte}** {art['nom']} — *{prix_unitaire} or/u* ➔ **🪙 {sous_total} or**")

        if not items_a_livrer:
            panier.clear()
            await interaction.response.send_message("❌ Articles indisponibles ou expirés.", ephemeral=True)
            return

        user_id = interaction.user.id
        solde_actuel = self.bot_instance.user_money.get(user_id, 0)
        if solde_actuel < total_a_payer:
            await interaction.response.send_message(
                f"❌ Solde insuffisant ! Total : **🪙 {total_a_payer} or** (tu as **🪙 {solde_actuel} or**).",
                ephemeral=True
            )
            return

        self.bot_instance.user_money[user_id] = solde_actuel - total_a_payer
        details_livraison = []
        self.bot_instance.historique_achats.setdefault(user_id, [])

        for art, qte, prix_unitaire in items_a_livrer:
            type_rec = art.get("type_recompense", "objet")
            if type_rec in ["role_illimite", "role_limite"] and art.get("role_id"):
                role = interaction.guild.get_role(art["role_id"])
                if role:
                    try:
                        await interaction.user.add_roles(role, reason=f"Achat panier : {art['nom']}")
                        if type_rec == "role_limite" and art.get("duree_totale_minutes"):
                            minutes = art["duree_totale_minutes"]
                            affichage = art.get("duree_affichage", f"{minutes} min")
                            self.bot_instance.roles_temporaires.append({
                                "guild_id": interaction.guild.id,
                                "user_id": user_id,
                                "role_id": role.id,
                                "expiration": datetime.now() + timedelta(minutes=minutes)
                            })
                            details_livraison.append(f"⏳ Rôle **{role.name}** ({affichage})")
                        else:
                            details_livraison.append(f"♾️ Rôle **{role.name}** (illimité)")
                    except discord.Forbidden:
                        details_livraison.append(f"⚠️ Impossible de donner **{role.name}**")
            elif type_rec == "or":
                gain_bonus = art.get("bonus_or", 0) * qte
                self.bot_instance.user_money[user_id] += gain_bonus
                details_livraison.append(f"💰 +{gain_bonus} or bonus ({art['nom']} x{qte})")

            self.bot_instance.user_inventories.setdefault(user_id, [])
            for _ in range(qte):
                self.bot_instance.user_inventories[user_id].append({
                    "nom": art["nom"],
                    "rarete": "Boutique",
                    "description": art["description"],
                    "image": "https://images.unsplash.com/photo-1513151233558-d860c5398176?w=500"
                })
                self.bot_instance.historique_achats[user_id].append({
                    "id": uuid.uuid4().hex[:8].upper(),
                    "guild_id": interaction.guild.id,
                    "nom": art["nom"],
                    "prix_paye": prix_unitaire,
                    "type_recompense": type_rec,
                    "role_id": art.get("role_id"),
                    "date": datetime.now()
                })
                if type_rec == "objet":
                    details_livraison.append(f"🎒 {art['nom']}")

        panier.clear()
        sauvegarder_donnees_globales(self.bot_instance)

        nouveau_solde = self.bot_instance.user_money[user_id]
        ticket_embed = construire_ticket_embed(
            guild=interaction.guild,
            user=interaction.user,
            lignes_ticket=lignes_ticket,
            total_paye=total_a_payer,
            nouveau_solde=nouveau_solde,
            details_livraison=details_livraison
        )

        mp_envoye = False
        try:
            await interaction.user.send(embed=ticket_embed)
            mp_envoye = True
        except (discord.Forbidden, discord.HTTPException):
            mp_envoye = False

        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        resume_txt = "\n".join(f"• {d}" for d in details_livraison) if details_livraison else "• Articles ajoutés"
        statut_mp = "📩 Ton **ticket de caisse** t'a été envoyé en MP !" if mp_envoye else "⚠️ Je n'ai pas pu t'envoyer le ticket en MP (vérifie que tes messages privés sont ouverts)."

        await interaction.response.edit_message(embeds=embeds, view=self)
        await interaction.followup.send(
            f"🎉 **Commande validée !** (**🪙 {total_a_payer} or**)\n{resume_txt}\n\n{statut_mp}",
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
        view_retrait = RetirerDuPanierView(self.bot_instance, self.guild_id, interaction.user.id, interaction.message, self)
        await interaction.response.send_message("➖ Sélectionne l'article à retirer (**-1 exemplaire**) :", view=view_retrait, ephemeral=True)

    @discord.ui.button(label="🗑️ Vider le panier", style=discord.ButtonStyle.red, row=1)
    async def btn_vider_panier(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return
        self.bot_instance.get_panier(self.guild_id, interaction.user.id).clear()
        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        await interaction.response.edit_message(embeds=embeds, view=self)


class PanneauBoutiqueView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=None)
        self.bot_instance = bot_instance

    @discord.ui.button(label="🛒 Ouvrir la Boutique", style=discord.ButtonStyle.blurple, custom_id="persistent_open_boutique")
    async def open_boutique(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await interaction.response.send_message("❌ Utilise la boutique sur un serveur.", ephemeral=True)
            return
        embeds = construire_embeds_boutique_et_panier(self.bot_instance, interaction.guild, interaction.user)
        await interaction.response.send_message(embeds=embeds, view=BoutiqueEtPanierView(self.bot_instance, interaction.guild.id), ephemeral=True)


# ==========================================
# REMBOURSEMENT & BOUTONS JOUEURS INTÉGRÉS À /solde
# ==========================================

class RemboursementSelect(discord.ui.Select):
    def __init__(self, bot_instance, user_id: int, guild_id: int, achats_eligibles: list):
        self.bot_instance = bot_instance
        self.user_id = user_id
        self.guild_id = guild_id
        self.achats_eligibles = achats_eligibles

        options = []
        for idx, achat in enumerate(achats_eligibles[:25]):
            prix = achat.get("prix_paye", 0)
            date_str = achat["date"].strftime("%d/%m %H:%M") if isinstance(achat.get("date"), datetime) else ""
            options.append(
                discord.SelectOption(
                    label=f"Rembourser {achat['nom']} (+{prix} or)"[:100],
                    description=f"Acheté le {date_str} • #{achat.get('id', idx + 1)}"[:100],
                    value=str(idx),
                    emoji="↩️"
                )
            )

        super().__init__(placeholder="Choisis l'achat à te faire rembourser...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        idx = int(self.values[0])
        if not (0 <= idx < len(self.achats_eligibles)):
            await interaction.response.edit_message(content="❌ Cet achat n'est plus disponible au remboursement.", view=None)
            return

        achat_cible = self.achats_eligibles[idx]
        historique = self.bot_instance.historique_achats.get(self.user_id, [])
        if achat_cible not in historique:
            await interaction.response.edit_message(content="❌ Cet achat a déjà été remboursé.", view=None)
            return

        limite = datetime.now() - timedelta(hours=DELAI_REMBOURSEMENT_HEURES)
        if not (isinstance(achat_cible.get("date"), datetime) and achat_cible["date"] >= limite):
            await interaction.response.edit_message(
                content=f"❌ Le délai de remboursement de **{DELAI_REMBOURSEMENT_HEURES}h** est dépassé pour cet achat.",
                view=None
            )
            return

        historique.remove(achat_cible)

        inventaire = self.bot_instance.user_inventories.get(self.user_id, [])
        for i_inv, item_inv in enumerate(inventaire):
            if item_inv.get("nom") == achat_cible.get("nom"):
                inventaire.pop(i_inv)
                break

        role_retire_msg = None
        if achat_cible.get("role_id") and interaction.guild and isinstance(interaction.user, discord.Member):
            role = interaction.guild.get_role(achat_cible["role_id"])
            if role and role in interaction.user.roles:
                try:
                    await interaction.user.remove_roles(role, reason="Remboursement boutique")
                    role_retire_msg = f"Rôle **{role.name}** retiré."
                except discord.Forbidden:
                    role_retire_msg = f"Rôle **{role.name}** non retiré (permission manquante)."

        montant_rembourse = int(achat_cible.get("prix_paye", 0))
        self.bot_instance.user_money[self.user_id] = self.bot_instance.user_money.get(self.user_id, 0) + montant_rembourse
        sauvegarder_donnees_globales(self.bot_instance)

        nouveau_solde = self.bot_instance.user_money[self.user_id]
        embed_avoir = discord.Embed(
            title="↩️ Confirmation de remboursement",
            description=(
                f"**Article :** {achat_cible['nom']}\n"
                f"**Montant remboursé :** **+🪙 {montant_rembourse} or**\n"
                f"**Nouveau solde :** **🪙 {nouveau_solde} or**"
                + (f"\n**Note :** {role_retire_msg}" if role_retire_msg else "")
            ),
            color=discord.Color.green()
        )
        try:
            await interaction.user.send(embed=embed_avoir)
        except (discord.Forbidden, discord.HTTPException):
            pass

        await interaction.response.edit_message(
            content=f"✅ Remboursement effectué : **+🪙 {montant_rembourse} or** pour **{achat_cible['nom']}** (nouveau solde : **🪙 {nouveau_solde} or**).",
            view=None
        )


class RemboursementView(discord.ui.View):
    def __init__(self, bot_instance, user_id: int, guild_id: int, achats_eligibles: list):
        super().__init__(timeout=90.0)
        self.add_item(RemboursementSelect(bot_instance, user_id, guild_id, achats_eligibles))


class PileOuFaceModal(discord.ui.Modal, title="🪙 Parier au Pile ou Face"):
    choix = discord.ui.TextInput(label="Ton choix ('Pile' ou 'Face')", placeholder="Pile", max_length=10)
    mise = discord.ui.TextInput(label="Mise en pièces d'or", placeholder="Ex: 20", max_length=10)

    def __init__(self, bot_instance):
        super().__init__()
        self.bot_instance = bot_instance

    async def on_submit(self, interaction: discord.Interaction):
        c_clean = self.choix.value.strip().capitalize()
        if c_clean not in ["Pile", "Face"]:
            await interaction.response.send_message("❌ Écris `Pile` ou `Face`.", ephemeral=True)
            return
        try:
            m_val = int(self.mise.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ Mise invalide.", ephemeral=True)
            return

        uid = interaction.user.id
        solde_actuel = self.bot_instance.user_money.get(uid, 0)
        if m_val <= 0 or solde_actuel < m_val:
            await interaction.response.send_message("❌ Mise invalide ou solde insuffisant.", ephemeral=True)
            return

        res = random.choice(["Pile", "Face"])
        if c_clean == res:
            self.bot_instance.user_money[uid] += m_val
            embed = discord.Embed(title="🎉 Gagné !", description=f"C'était **{res}** ! Tu gagnes **+{m_val} pièces d'or**.", color=discord.Color.green())
        else:
            self.bot_instance.user_money[uid] -= m_val
            embed = discord.Embed(title="😢 Perdu...", description=f"C'était **{res}**... Tu perds **-{m_val} pièces d'or**.", color=discord.Color.red())

        sauvegarder_donnees_globales(self.bot_instance)
        await interaction.response.send_message(embed=embed)


class SoldeActionsView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=180.0)
        self.bot_instance = bot_instance

    @discord.ui.button(label="💼 Travailler (6h)", style=discord.ButtonStyle.green, row=0)
    async def btn_work(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        maintenant = datetime.now()
        if uid in self.bot_instance.dernier_work and maintenant < self.bot_instance.dernier_work[uid] + timedelta(hours=6):
            restant = (self.bot_instance.dernier_work[uid] + timedelta(hours=6)) - maintenant
            h, m = int(restant.total_seconds() // 3600), int((restant.total_seconds() % 3600) // 60)
            await interaction.response.send_message(f"⏳ Tu es fatigué. Reviens dans **{h}h et {m}min**.", ephemeral=True)
            return

        self.bot_instance.dernier_work[uid] = maintenant
        gain = random.randint(5, 25)
        self.bot_instance.user_money[uid] = self.bot_instance.user_money.get(uid, 0) + gain
        sauvegarder_donnees_globales(self.bot_instance)
        await interaction.response.send_message(f"💼 Travail accompli ! Tu as gagné **{gain} pièces d'or** !", ephemeral=True)

    @discord.ui.button(label="🪙 Pile ou Face", style=discord.ButtonStyle.blurple, row=0)
    async def btn_pof(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PileOuFaceModal(self.bot_instance))

    @discord.ui.button(label="🎴 Tirer Carte (24h)", style=discord.ButtonStyle.secondary, row=0)
    async def btn_tirer_carte(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.bot_instance.cartes_list:
            await interaction.response.send_message("❌ Aucune carte disponible.", ephemeral=True)
            return
        uid = interaction.user.id
        maintenant = datetime.now()
        if uid in self.bot_instance.dernier_tirage:
            prochain = self.bot_instance.dernier_tirage[uid] + timedelta(hours=24)
            if maintenant < prochain:
                restant = prochain - maintenant
                h, m = int(restant.total_seconds() // 3600), int((restant.total_seconds() % 3600) // 60)
                await interaction.response.send_message(f"⏳ Prochain tirage dans **{h}h et {m}min**.", ephemeral=True)
                return

        self.bot_instance.dernier_tirage[uid] = maintenant
        carte = random.choice(self.bot_instance.cartes_list)
        self.bot_instance.user_inventories.setdefault(uid, []).append(carte)
        sauvegarder_donnees_globales(self.bot_instance)

        embed = discord.Embed(
            title=f"🎴 Tirage de {interaction.user.name} : {carte['nom']}",
            description=f"**Rareté :** {carte['rarete']}\n{carte['description']}",
            color=discord.Color.gold()
        )
        chemin_img = carte.get("image_fichier")
        if chemin_img and os.path.exists(chemin_img):
            fichier = discord.File(chemin_img, filename=os.path.basename(chemin_img))
            embed.set_image(url=f"attachment://{os.path.basename(chemin_img)}")
            await interaction.response.send_message(file=fichier, embed=embed)
        elif carte.get("image"):
            embed.set_image(url=carte["image"])
            await interaction.response.send_message(embed=embed)
        else:
            await interaction.response.send_message(embed=embed)

    @discord.ui.button(label="🎒 Inventaire", style=discord.ButtonStyle.secondary, row=1)
    async def btn_inventaire(self, interaction: discord.Interaction, button: discord.ui.Button):
        user_inv = self.bot_instance.user_inventories.get(interaction.user.id, [])
        if not user_inv:
            await interaction.response.send_message("❌ Ton inventaire est vide.", ephemeral=True)
            return
        embed = discord.Embed(title=f"🎒 Inventaire de {interaction.user.name}", color=discord.Color.blurple())
        for idx, c in enumerate(user_inv[:25], start=1):
            embed.add_field(name=f"#{idx} - {c['nom']} ({c['rarete']})", value=c['description'], inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="↩️ Remboursement", style=discord.ButtonStyle.red, row=1)
    async def btn_remboursement(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = interaction.guild.id if interaction.guild else None
        eligibles = get_achats_remboursables(self.bot_instance, interaction.user.id, guild_id=guild_id)
        if not eligibles:
            await interaction.response.send_message(
                f"❌ Aucun achat éligible au remboursement (délai : **{DELAI_REMBOURSEMENT_HEURES}h**).",
                ephemeral=True
            )
            return
        view = RemboursementView(self.bot_instance, interaction.user.id, guild_id, eligibles)
        await interaction.response.send_message(
            f"↩️ Sélectionne l'achat à rembourser (délai : **{DELAI_REMBOURSEMENT_HEURES}h**) :",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(label="🏆 Classement Or", style=discord.ButtonStyle.secondary, row=1)
    async def btn_top_or(self, interaction: discord.Interaction, button: discord.ui.Button):
        joueurs = {uid: m for uid, m in self.bot_instance.user_money.items() if m > 0}
        if not joueurs:
            await interaction.response.send_message("📉 Personne n'a encore d'or.", ephemeral=True)
            return
        classement = sorted(joueurs.items(), key=lambda x: x[1], reverse=True)[:10]
        embed = discord.Embed(title="🏆 Classement des Plus Riches", color=discord.Color.gold())
        medailles = ["🥇", "🥈", "🥉"]
        for rang, (uid, montant) in enumerate(classement, start=1):
            membre = interaction.guild.get_member(uid) if interaction.guild else None
            nom_aff = membre.display_name if membre else f"Utilisateur ({uid})"
            icone = medailles[rang - 1] if rang <= 3 else f"**#{rang}**"
            embed.add_field(name=f"{icone} — {nom_aff}", value=f"🪙 **{montant} pièces d'or**", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


# CRÉATION DE L'OBJET BOT EN PREMIER
bot = MarcoBot()


@bot.event
async def on_ready():
    print(f"Connecté en tant que {bot.user} (ID: {bot.user.id}) sur {len(bot.guilds)} serveur(s).")


def get_bot_message_channel(guild, fallback_channel=None):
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
    salon_quiz_id = bot.salons_quiz_serveurs.get(guild.id)
    if salon_quiz_id:
        channel = guild.get_channel(salon_quiz_id)
        if channel:
            return channel
    return fallback_channel


# ==========================================
# RÉPONSE INTELLIGENTE IA GROQ
# ==========================================

async def generer_reponse_ia(message: discord.Message):
    if not bot.groq_client:
        await message.reply("⚠️ L'IA n'est pas encore activée (ajoute `GROQ_API_KEY` dans l'environnement du bot).")
        return

    contenu_propre = message.content.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip()
    if not contenu_propre:
        contenu_propre = "Salut ! Présente-toi brièvement et explique ce que tu sais faire sur ce serveur."

    system_prompt = (
        "Tu es marcobot, l'assistant intelligent et sympa d'un serveur Discord. "
        "Réponds en français de façon claire, directe, utile et amicale (pas trop long pour Discord, max 1500 caractères). "
        "Tu sais que les commandes du serveur sont /quetes_journalieres, /quiz, /solde et /configuration (pour les admins)."
    )

    modeles_candidats = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    dernier_erreur = None

    async with message.channel.typing():
        for modele_id in modeles_candidats:
            try:
                completion = await bot.groq_client.chat.completions.create(
                    model=modele_id,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": contenu_propre}
                    ],
                    max_tokens=600,
                    temperature=0.7
                )
                reponse = (completion.choices[0].message.content or "").strip()
                if reponse:
                    await message.reply(reponse[:1950])
                    return
            except Exception as e:
                dernier_erreur = e

    await message.reply(f"❌ Erreur IA : `{dernier_erreur}`")


# ==========================================
# ÉCOUTEUR DE MESSAGES (QUIZ + QUÊTE CHAT + IA)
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

    # 2. Progression des quêtes chat actives acceptées
    quetes_actives = bot.get_quetes_actives()
    for quete in quetes_actives:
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

    # 3. Réponse IA si activée sur le serveur et @mentionné (ou réponse directe au bot, ou salon IA dédié)
    if bot.ia_active_serveurs.get(message.guild.id, True):
        salon_ia_id = bot.salons_ia_serveurs.get(message.guild.id)
        est_mentionne = bot.user in message.mentions
        est_reponse_au_bot = (
            message.reference is not None
            and isinstance(message.reference.resolved, discord.Message)
            and message.reference.resolved.author.id == bot.user.id
        )
        dans_salon_ia = (salon_ia_id is not None and channel_id == salon_ia_id)

        if dans_salon_ia or est_mentionne or est_reponse_au_bot:
            await generer_reponse_ia(message)

    await bot.process_commands(message)


# ==========================================
# ÉCOUTEUR VOCAL (QUÊTE VOCAL)
# ==========================================
@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot:
        return
    if before.channel is None and after.channel is not None:
        user_id = member.id
        quetes_actives = bot.get_quetes_actives()
        for quete in quetes_actives:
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
# COMMANDES SLASH DU BOT
# ==========================================

# 1. /configuration (TOUT-EN-UN ADMIN)
@bot.tree.command(name="configuration", description="[Admin] Panneau centralisé pour tout configurer (Salons, IA, Boutique, Quêtes, Quiz, Or, Cartes).")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def configuration(interaction: discord.Interaction):
    if not est_admin_interaction(interaction):
        await interaction.response.send_message("❌ Accès refusé : cette commande est réservée aux administrateurs.", ephemeral=True)
        return
    embed = generer_embed_configuration(bot, interaction.guild, onglet="salons")
    view = ConfigurationView(bot, onglet="salons")
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# 2. /quetes_journalieres
class QueteSelect(discord.ui.Select):
    def __init__(self, bot_instance):
        self.bot_instance = bot_instance
        quetes_actives = self.bot_instance.get_quetes_actives()
        options = []
        for index, quete in enumerate(quetes_actives[:25]):
            type_q = quete.get("type", "chat").upper()
            emoji = "🎙️" if type_q == "VOCAL" else "💬"
            exp_txt = f" • Exp: {formater_temps_restant(quete.get('expiration'))}" if quete.get("expiration") else ""
            desc = f"{quete['description']} (+{quete['recompense_or']} or • {type_q}{exp_txt})"
            options.append(discord.SelectOption(label=quete["titre"][:100], description=desc[:100], value=str(index), emoji=emoji))
        super().__init__(placeholder="Choisis une quête à accepter...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        quetes_actives = self.bot_instance.get_quetes_actives()
        index = int(self.values[0])
        if not (0 <= index < len(quetes_actives)):
            await interaction.response.send_message("❌ Cette quête a expiré ou n'existe plus.", ephemeral=True)
            return

        quete = quetes_actives[index]
        user_id = interaction.user.id
        cle_suivi = (user_id, quete["id"])

        if est_quete_validee(self.bot_instance, user_id, quete):
            await interaction.response.send_message(f"✅ Tu as déjà accompli **{quete['titre']}** !", ephemeral=True)
            return
        if cle_suivi in self.bot_instance.quetes_acceptees:
            await interaction.response.send_message(f"⏳ Tu as déjà accepté **{quete['titre']}** !", ephemeral=True)
            return

        self.bot_instance.quetes_acceptees.add(cle_suivi)
        self.bot_instance.progression_messages[cle_suivi] = 0
        await interaction.response.send_message(f"✅ Quête acceptée : **{quete['titre']}** !\n**Objectif :** {quete['description']}", ephemeral=True)


class DynamicQueteView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=None)
        if bot_instance.get_quetes_actives():
            self.add_item(QueteSelect(bot_instance))


@bot.tree.command(name="quetes_journalieres", description="Voir et accepter les quêtes journalières.")
@app_commands.describe(role_a_mentionner="Rôle optionnel à mentionner")
async def quetes_journalieres(interaction: discord.Interaction, role_a_mentionner: discord.Role = None):
    quetes_actives = bot.get_quetes_actives()
    embed = discord.Embed(
        title="🌟 Quêtes Journalières",
        description="Sélectionne une quête dans le menu déroulant ci-dessous pour **l'accepter** avant de l'accomplir !",
        color=discord.Color.gold()
    )
    content_text = f"{role_a_mentionner.mention} 📢 **Nouvelles quêtes disponibles !**" if role_a_mentionner else None
    allowed = discord.AllowedMentions(roles=True, everyone=True)

    if not quetes_actives:
        embed.add_field(name="Aucune quête active", value="Reviens plus tard !", inline=False)
        await interaction.response.send_message(content=content_text, embed=embed, allowed_mentions=allowed)
    else:
        for i, q in enumerate(quetes_actives[:25], start=1):
            exp_ligne = f"\n**Expire dans :** ⏳ {formater_temps_restant(q.get('expiration'))}" if q.get("expiration") else ""
            embed.add_field(
                name=f"Quête #{i} : {q['titre']}",
                value=f"**Objectif :** {q['description']}\n**Récompense :** {q['recompense_or']} pièces d'or\n**Type :** {q.get('type', 'chat').upper()}{exp_ligne}",
                inline=False
            )
        await interaction.response.send_message(content=content_text, embed=embed, view=DynamicQueteView(bot), allowed_mentions=allowed)


# 3. /quiz (ADMIN)
@bot.tree.command(name="quiz", description="[Admin] Lancer un quiz dans le salon dédié (le premier qui écrit la bonne réponse gagne l'or).")
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
@app_commands.describe(numero="Numéro précis d'un quiz (laisser vide pour un quiz aléatoire)", role_a_mentionner="Rôle optionnel à mentionner")
async def quiz(interaction: discord.Interaction, numero: int = None, role_a_mentionner: discord.Role = None):
    if not est_admin_interaction(interaction):
        await interaction.response.send_message("❌ Accès refusé : seuls les administrateurs peuvent lancer un quiz.", ephemeral=True)
        return
    if not bot.quiz_list:
        await interaction.response.send_message("❌ Aucun quiz disponible. Ajoute-en via `/configuration` !", ephemeral=True)
        return

    if numero is not None:
        index = numero - 1
        if not (0 <= index < len(bot.quiz_list)):
            await interaction.response.send_message(f"❌ Numéro invalide (entre **1** et **{len(bot.quiz_list)}**).", ephemeral=True)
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
        await interaction.response.send_message(f"✅ Le quiz a été lancé dans {salon_cible.mention} !", ephemeral=True)
    else:
        await interaction.response.send_message(content=content_text, embed=embed, allowed_mentions=allowed)


# 4. /solde
@bot.tree.command(name="solde", description="Solde, travail, casino, cartes et achats.")
async def solde(interaction: discord.Interaction, membre: discord.Member = None):
    cible = membre or interaction.user
    or_actuel = bot.user_money.get(cible.id, 0)
    embed = discord.Embed(
        title=f"💰 Portefeuille de {cible.display_name}",
        description=f"**{or_actuel} pièces d'or**\n\nUtilise les boutons ci-dessous pour travailler, parier, tirer ta carte quotidienne, ouvrir ton inventaire ou te faire rembourser :",
        color=discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed, view=SoldeActionsView(bot))


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "❌ Accès refusé : cette commande est réservée aux administrateurs."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


if DISCORD_TOKEN:
    bot.run(DISCORD_TOKEN)
else:
    print("Erreur : Token introuvable.")
