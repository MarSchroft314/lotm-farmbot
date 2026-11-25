"""Full-novel (Book 1, Volumes 1-8, Chapters 1-1394) Lord of the Mysteries canon matrix and scorer.

Provides:
- Complete 22 Pathways x 10 Sequences (Seq 9 -> Seq 0), interchangeable groups, 9 Sefirot,
  Great Old Ones / Pillars, signature Beyonder abilities, Tarot Club, organizations, and
  Sealed Artifacts.
- Chronological facts from Volumes 1-8 (Zhou Mingrui / Tingen through Klein's Fool apotheosis
  and slumber / Melissa's niece epilogue).
- generate_novel_qa(): programmatic canonical Q&A seed for quiz_db.json.
- score_canon_options(question, options): deterministic rule & entity scorer with cross-entity
  distractor elimination.
"""

from __future__ import annotations

import difflib
import math
import re
from typing import Dict, List, Optional, Tuple

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_SEQ_NUM_RE = re.compile(r"\b(?:sequence|seq\.?)\s*([0-9])\b", re.IGNORECASE)
_HYPHEN_CODE_RE = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b")

_IRREG_STEMS = {
    "awoke": "awaken",
    "awakened": "awaken",
    "awakening": "awaken",
    "slew": "slay",
    "slain": "slay",
    "stole": "steal",
    "stolen": "steal",
    "forged": "forge",
    "grazed": "graze",
    "grazes": "graze",
    "grazing": "graze",
    "grafted": "graft",
    "grafting": "graft",
    "wielded": "wield",
    "died": "die",
    "dying": "die",
    "defeated": "defeat",
    "created": "create",
    "built": "build",
    "founded": "found",
    "wore": "wear",
    "wearing": "wear",
    "chose": "choose",
    "chosen": "choose",
    "knew": "know",
    "known": "know",
    "wrote": "write",
    "written": "write",
}


def norm_text(s: str) -> str:
    return " ".join(_NON_ALNUM_RE.sub(" ", (s or "").lower()).split())


def _toks(s: str) -> set[str]:
    return set(norm_text(s).split())


def _stem_toks(s: str) -> set[str]:
    out = set()
    low = (s or "").lower()
    # Keep full hyphenated codes (e.g. 0-05, 0-08, 2-049) atomic without emitting bare "0"
    for code in _HYPHEN_CODE_RE.findall(low):
        out.add(code)
        out.add(code.replace("-", ""))
    cleaned = _HYPHEN_CODE_RE.sub(" ", low)
    for t in norm_text(cleaned).split():
        if t == "0":
            continue
        out.add(t)
        if t in _IRREG_STEMS:
            out.add(_IRREG_STEMS[t])
        if len(t) > 4 and t.endswith("es"):
            out.add(t[:-2])
            out.add(t[:-1])
        elif len(t) > 3 and t.endswith("s"):
            out.add(t[:-1])
        if len(t) > 5 and t.endswith("ed"):
            out.add(t[:-2])
            out.add(t[:-1])
        if len(t) > 5 and t.endswith("ing"):
            out.add(t[:-3])
            out.add(t[:-3] + "e")
    return out


_LORE_STOPWORDS = {
    "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
    "is", "was", "are", "were", "be", "been", "the", "of", "in", "to", "a",
    "an", "did", "does", "do", "for", "and", "or", "his", "her", "their",
    "from", "with", "into", "onto", "over", "inside", "outside", "while",
    "during", "through", "by", "on", "at", "as", "that", "this", "these",
    "mystical", "item", "artifact", "ability", "identity", "pathway", "sequence",
    "name", "called", "allowed", "allow", "allows", "used", "use", "commonly",
    "other", "others", "one", "most", "famous", "main", "containing", "grade",
}


# Complete 22 Beyonder Pathways (Sequence 9 -> Sequence 0), neighboring groups, Sefirot, ATS, & key abilities.
PATHWAYS: List[Dict[str, object]] = [
    {
        "name": "Fool",
        "aliases": ["Seer", "Seer Pathway", "Fool Pathway", "The Fool"],
        "group": "Lord of the Mysteries",
        "sefirot": "Sefirah Castle",
        "ats": "Lord of the Mysteries",
        "org": ["Secret Order", "Church of the Fool"],
        "seqs": {
            9: "Seer",
            8: "Clown",
            7: "Magician",
            6: "Faceless",
            5: "Marionettist",
            4: "Bizarro Sorcerer",
            3: "Scholar of Yore",
            2: "Miracle Invoker",
            1: "Attendant of Mysteries",
            0: "Fool",
        },
        "abilities": {
            9: ["divination", "spirit vision", "danger intuition", "cogitation"],
            8: ["agile body", "paper dagger", "balance", "facial expression control", "acrobatics"],
            7: ["flaming jump", "air bullet", "paper figurine substitutes", "damage transfer", "illusion", "water breathing", "drawing paper as weapons"],
            6: ["shapeshifting", "appearance change", "disguise", "faceless"],
            5: ["spirit body threads", "marionette control"],
            4: ["worms of spirit", "maggot swarm", "splitting worms", "marionette swap"],
            3: ["historical void", "historical projection", "summon from history"],
            2: ["granting wishes", "miracle", "resurrection", "utopia"],
            1: ["grafting", "reassembly", "realm of mysteries", "concealed kingdom"],
            0: ["fooling", "blind stupidity", "fooling time", "fooling history", "fooling fate"],
        },
        "traits": ["spirit body threads", "paper figurine", "flaming jump", "air bullet", "historical void", "grafting", "marionettist", "klein moretti", "zaratul", "antigonus"],
    },
    {
        "name": "Error",
        "aliases": ["Marauder", "Marauder Pathway", "Error Pathway", "Swindler"],
        "group": "Lord of the Mysteries",
        "sefirot": "Sefirah Castle",
        "ats": "Lord of the Mysteries",
        "org": ["Zoroast Family", "Jacob Family"],
        "seqs": {
            9: "Marauder",
            8: "Swindler",
            7: "Cryptologist",
            6: "Prometheus",
            5: "Dream Stealer",
            4: "Parasite",
            3: "Mentor of Deceit",
            2: "Trojan Horse of Destiny",
            1: "Worm of Time",
            0: "Error",
        },
        "abilities": {
            9: ["sleight of hand", "pickpocket", "theft", "stealing"],
            8: ["deception", "persuasion", "con", "swindling"],
            7: ["decryption", "code breaking", "deciphering"],
            6: ["stealing beyonder powers", "theft of flame", "stealing thoughts"],
            5: ["stealing dreams", "dream manipulation", "stealing actions"],
            4: ["parasitism", "worms of time", "host control"],
            3: ["deceiving fate", "deceit", "misdirection"],
            2: ["stealing destiny", "usurping fate", "trojan horse"],
            1: ["time manipulation", "loop of time", "stopping time", "aging", "clock"],
            0: ["creating errors", "exploiting loopholes", "monocle"],
        },
        "traits": ["time manipulation", "parasite", "worms of time", "amon", "pallez zoroast", "monocle", "theft", "stealing destiny"],
    },
    {
        "name": "Door",
        "aliases": ["Apprentice", "Apprentice Pathway", "Door Pathway"],
        "group": "Lord of the Mysteries",
        "sefirot": "Sefirah Castle",
        "ats": "Lord of the Mysteries",
        "org": ["Abraham Family", "Aurora Order (fragment)"],
        "seqs": {
            9: "Apprentice",
            8: "Trickmaster",
            7: "Astrologer",
            6: "Scribe",
            5: "Traveler",
            4: "Secrets Sorcerer",
            3: "Wanderer",
            2: "Planeswalker",
            1: "Key of Stars",
            0: "Door",
        },
        "abilities": {
            9: ["door opening", "passing through walls", "escaping barriers", "unlocking"],
            8: ["flashbang", "freezing wind", "electric shock", "tumble", "fog", "flash"],
            7: ["astrology", "astrolabe", "crystal ball", "divination"],
            6: ["recording beyonder powers", "replicating abilities"],
            5: ["teleportation", "spirit world travel", "blinking"],
            4: ["space concealment", "exile", "spatial cage"],
            3: ["wandering cosmos", "astral projection", "starlight"],
            2: ["reproducing scenes", "conceptual travel", "spatial avatar"],
            1: ["spatial positioning", "starlight", "sealed space"],
            0: ["sealing", "opening any door", "infinite space"],
        },
        "traits": ["teleportation", "recording", "passing through walls", "fors wall", "bethel abraham", "mr door", "astrologer"],
    },
    {
        "name": "Visionary",
        "aliases": ["Spectator", "Spectator Pathway", "Visionary Pathway"],
        "group": "God Almighty",
        "sefirot": "Chaos Sea",
        "ats": "God Almighty",
        "org": ["Psychology Alchemists", "Twilight Hermit Order"],
        "seqs": {
            9: "Spectator",
            8: "Telepathist",
            7: "Psychiatrist",
            6: "Hypnotist",
            5: "Dreamwalker",
            4: "Manipulator",
            3: "Dream Weaver",
            2: "Discerner",
            1: "Author",
            0: "Visionary",
        },
        "abilities": {
            9: ["body language reading", "observation", "microexpressions", "calm detachment"],
            8: ["mind reading", "reading surface thoughts", "telepathy"],
            7: ["placate", "soothing frenzy", "psychological cue", "frenzy"],
            6: ["hypnosis", "battle hypnosis", "memory manipulation"],
            5: ["entering dreams", "guidance in dreams", "dragon scales", "mind storm"],
            4: ["mind domain", "emotional manipulation", "incomplete mythical creature form"],
            3: ["weaving dreams into reality", "virtual persona"],
            2: ["reading sea of collective subconscious", "discernment"],
            1: ["authoring fate", "reasonable development", "quill of alzuhod"],
            0: ["envisioning", "imagining into reality", "mind world"],
        },
        "traits": ["mind reading", "hypnosis", "placate", "audrey hall", "susie", "adam", "ankewelt", "reasonable development"],
    },
    {
        "name": "Tyrant",
        "aliases": ["Sailor", "Sailor Pathway", "Tyrant Pathway", "Storm"],
        "group": "God Almighty",
        "sefirot": "Chaos Sea",
        "ats": "God Almighty",
        "org": ["Church of the Lord of Storms", "Mandated Punishers"],
        "seqs": {
            9: "Sailor",
            8: "Folk of Rage",
            7: "Seafarer",
            6: "Wind-blessed",
            5: "Ocean Songster",
            4: "Cataclysmic Interrer",
            3: "Sea King",
            2: "Calamity",
            1: "Thunder God",
            0: "Tyrant",
        },
        "abilities": {
            9: ["night vision", "swimming", "water breathing", "balance on ship", "superhuman strength"],
            8: ["berserk strength", "rage burst"],
            7: ["water magic", "navigating storms", "aquatic control"],
            6: ["flight", "gliding", "wind blades", "gale"],
            5: ["lightning strike", "sonic roar", "singing lightning"],
            4: ["tsunami", "earthquake", "storm calamity"],
            3: ["controlling sea creatures", "lightning storm", "ruling oceans"],
            2: ["natural disasters", "hurricane", "electromagnetic calamity"],
            1: ["divine thunder", "turning into lightning"],
            0: ["tyranny", "total storm authority", "leodero"],
        },
        "traits": ["lightning", "flight", "water", "storm", "alger wilson", "leodero", "tyrant"],
    },
    {
        "name": "Sun",
        "aliases": ["Bard", "Bard Pathway", "Sun Pathway", "Eternal Blazing Sun"],
        "group": "God Almighty",
        "sefirot": "Chaos Sea",
        "ats": "God Almighty",
        "org": ["Church of the Eternal Blazing Sun", "Inquisition", "City of Silver"],
        "seqs": {
            9: "Bard",
            8: "Light Suppliant",
            7: "Solar High Priest",
            6: "Notary",
            5: "Priest of Light",
            4: "Unshadowed",
            3: "Justice Mentor",
            2: "Lightseeker",
            1: "White Angel",
            0: "Sun",
        },
        "abilities": {
            9: ["inspiring song", "courage hymn", "bard music", "buff allies"],
            8: ["summoning light", "radiance", "holiness"],
            7: ["sunlight", "purification", "holy light", "anti-undead"],
            6: ["contract notarization", "boosting beyonder effects", "effective oath"],
            5: ["light of purification", "cleansing corruption", "oath", "flaring sun"],
            4: ["unshadowed spear", "unshadowed domain", "banishing darkness"],
            3: ["order", "purging evil", "justice decree"],
            2: ["blazing sun incarnate", "dispelling darkness"],
            1: ["purest light", "angelic radiance"],
            0: ["aucuses", "eternal light", "star authority"],
        },
        "traits": ["purification", "notary", "contract", "derrick berg", "aucuses", "unshadowed"],
    },
    {
        "name": "White Tower",
        "aliases": ["Reader", "Reader Pathway", "White Tower Pathway", "Knowledge"],
        "group": "God Almighty",
        "sefirot": "Chaos Sea",
        "ats": "God Almighty",
        "org": ["Church of the God of Knowledge and Wisdom", "Lenburg"],
        "seqs": {
            9: "Reader",
            8: "Student of Ratiocination",
            7: "Detective",
            6: "Polymath",
            5: "Mysticism Magister",
            4: "Prophet",
            3: "Cognizer",
            2: "Wisdom Angel",
            1: "Omniscient Eye",
            0: "White Tower",
        },
        "abilities": {
            9: ["enhanced memory", "rapid reading", "learning rituals"],
            8: ["deductive reasoning", "logic", "crime scene analysis"],
            7: ["combat prediction", "weakness analysis", "forensics"],
            6: ["analyzing and imitating beyonder powers", "broad knowledge"],
            5: ["spell creation", "custom mysticism spells"],
            4: ["danger prophecy", "foresight", "premonition"],
            3: ["grasping essence of phenomena", "dispel"],
            2: ["encyclopedic wisdom", "mirroring spells"],
            1: ["seeing all secrets", "omniscient gaze"],
            0: ["herabergen", "omniscience", "spell foundation"],
        },
        "traits": ["deduction", "edwina edwards", "herabergen", "polymath", "white tower", "lenberg"],
    },
    {
        "name": "Hanged Man",
        "aliases": ["Secrets Suppliant", "Secrets Suppliant Pathway", "Hanged Man Pathway"],
        "group": "God Almighty",
        "sefirot": "Chaos Sea",
        "ats": "God Almighty",
        "org": ["Aurora Order"],
        "seqs": {
            9: "Secrets Suppliant",
            8: "Listener",
            7: "Shadow Ascetic",
            6: "Rose Bishop",
            5: "Shepherd",
            4: "Black Knight",
            3: "Trinity Templar",
            2: "Profane Presbyter",
            1: "Dark Angel",
            0: "Hanged Man",
        },
        "abilities": {
            9: ["ritual magic", "dealing with evil entities", "mystic knowledge"],
            8: ["hearing hidden whispers", "listening to deities", "sound sensitivity"],
            7: ["controlling shadows", "shadow concealment", "turning into shadow"],
            6: ["flesh and blood magic", "blood regeneration", "reshaping organs"],
            5: ["grazing souls", "absorbing beyonder characteristics and souls"],
            4: ["degeneration", "shadow armor", "fallen corruption"],
            3: ["flesh spirit shadow trinity", "curse"],
            2: ["blasphemy", "degenerate authority"],
            1: ["sasrir", "corruption", "degeneration dominion"],
            0: ["true creator", "bearing sins", "sacrifice"],
        },
        "traits": ["grazing souls", "creeping hunger", "flesh and blood", "true creator", "aurora order", "lovia", "sasrir"],
    },
    {
        "name": "Darkness",
        "aliases": ["Sleepless", "Sleepless Pathway", "Darkness Pathway", "Evernight"],
        "group": "Eternal Darkness",
        "sefirot": "River of Eternal Darkness",
        "ats": "Eternal Darkness",
        "org": ["Church of the Evernight Goddess", "Nighthawks"],
        "seqs": {
            9: "Sleepless",
            8: "Midnight Poet",
            7: "Nightmare",
            6: "Soul Assurer",
            5: "Spirit Warlock",
            4: "Nightwatcher",
            3: "Horror Bishop",
            2: "Servant of Concealment",
            1: "Knight of Misfortune",
            0: "Darkness",
        },
        "abilities": {
            9: ["minimal sleep", "nocturnal strength boost", "dark vision"],
            8: ["pacifying poems", "suppressing spirit", "sleep poetry"],
            7: ["dream invasion", "pulling into dreams", "dream manipulation"],
            6: ["calming rampant spirits", "requiem"],
            5: ["commanding natural and resentful spirits", "spirit channeling"],
            4: ["darkness domain", "horror", "nocturnal concealment"],
            3: ["mental terror", "fear inducement"],
            2: ["concealment", "arianna", "hiding secrets and spaces"],
            1: ["misfortune", "calamity curse"],
            0: ["amanises", "evernight", "concealment and tranquility"],
        },
        "traits": ["dream", "nightmare", "nighthawks", "dunn smith", "leonard mitchell", "evernight", "amanises", "concealment"],
    },
    {
        "name": "Death",
        "aliases": ["Corpse Collector", "Corpse Collector Pathway", "Death Pathway"],
        "group": "Eternal Darkness",
        "sefirot": "River of Eternal Darkness",
        "ats": "Eternal Darkness",
        "org": ["Numinous Episcopate", "Balam Empire"],
        "seqs": {
            9: "Corpse Collector",
            8: "Gravedigger",
            7: "Spirit Medium",
            6: "Spirit Guide",
            5: "Gatekeeper",
            4: "Undying",
            3: "Ferryman",
            2: "Death Consul",
            1: "Pale Emperor",
            0: "Death",
        },
        "abilities": {
            9: ["corpse resistance", "talking with corpses", "resisting cold and decay"],
            8: ["combatting undead", "spirit sight", "tomb knowledge"],
            7: ["spirit channeling", "mediumship", "commanding zombies"],
            6: ["guiding spirits", "undead army", "slumber"],
            5: ["underworld gate", "internal underworld", "summoning underworld spirits"],
            4: ["resurrection cycle", "death immunity", "amnesia every 60 years"],
            3: ["river styx water", "ferry of death", "passing souls"],
            2: ["enslaving the dead", "azik eggers", "pale authority"],
            1: ["pale annihilation", "absolute death dominion"],
            0: ["salinger", "end of all life", "underworld ruler"],
        },
        "traits": ["corpse", "undead", "underworld", "azik eggers", "salinger", "daly simone", "frye", "river styx"],
    },
    {
        "name": "Twilight Giant",
        "aliases": ["Warrior", "Warrior Pathway", "Twilight Giant Pathway", "Combat"],
        "group": "Eternal Darkness",
        "sefirot": "River of Eternal Darkness",
        "ats": "Eternal Darkness",
        "org": ["Church of the God of Combat", "Feysac Empire"],
        "seqs": {
            9: "Warrior",
            8: "Pugilist",
            7: "Weapon Master",
            6: "Dawn Paladin",
            5: "Guardian",
            4: "Demon Hunter",
            3: "Silver Knight",
            2: "Glory",
            1: "Hand of God",
            0: "Twilight Giant",
        },
        "abilities": {
            9: ["mastery of weapons", "superhuman physique", "combat instinct"],
            8: ["close-quarters fist fighting", "agility", "weak-point strikes"],
            7: ["expert with all weapons", "mystic armament proficiency"],
            6: ["light of dawn", "hurricane of light", "dawn armor"],
            5: ["shield of light", "absolute defense", "guardian"],
            4: ["hunting demons", "eye of demon hunting", "mercury alchemy", "mind concealment"],
            3: ["mercury blades", "light-speed slash", "silver rapier"],
            2: ["blessing of glory", "resisting decline"],
            1: ["twilight sword", "divine might"],
            0: ["aurmir", "badheil", "twilight", "decay of time"],
        },
        "traits": ["light of dawn", "colin iliad", "badheil", "aurmir", "silver knight", "twilight"],
    },
    {
        "name": "Red Priest",
        "aliases": ["Hunter", "Hunter Pathway", "Red Priest Pathway"],
        "group": "Calamity of Destruction",
        "sefirot": "City of Calamity",
        "ats": "Calamity of Destruction",
        "org": ["Iron and Blood Cross Order", "Sauron Family", "Einhorn Family"],
        "seqs": {
            9: "Hunter",
            8: "Provoker",
            7: "Pyromaniac",
            6: "Conspirator",
            5: "Reaper",
            4: "Iron-blooded Knight",
            3: "War Bishop",
            2: "Weather Warlock",
            1: "Conqueror",
            0: "Red Priest",
        },
        "abilities": {
            9: ["enhanced tracking senses", "trap setting", "wilderness survival", "heightened senses"],
            8: ["provoking", "taunting", "enraging enemies", "aggro"],
            7: ["fire manipulation", "flames", "crimson fireballs", "fire raven"],
            6: ["cunning conspiracies", "weakness exploitation", "misdirection"],
            5: ["culling blow", "lethal weakness strike", "slaughter"],
            4: ["steel army", "linking allies strength", "iron blooded"],
            3: ["chain of command", "war rally", "weather fog"],
            2: ["controlling weather", "crimson fire storm", "lightning and frost"],
            1: ["conquest", "subduing armies", "medici"],
            0: ["war", "destroying everything", "sauron einhorn medici"],
        },
        "traits": ["enhanced tracking senses", "trap", "fire", "provoker", "danitz", "anderson hood", "medici"],
    },
    {
        "name": "Demoness",
        "aliases": ["Assassin", "Assassin Pathway", "Demoness Pathway", "Witch"],
        "group": "Calamity of Destruction",
        "sefirot": "City of Calamity",
        "ats": "Calamity of Destruction",
        "org": ["Demoness Sect"],
        "seqs": {
            9: "Assassin",
            8: "Instigator",
            7: "Witch",
            6: "Demoness of Pleasure",
            5: "Demoness of Affliction",
            4: "Demoness of Despair",
            3: "Demoness of Unaging",
            2: "Demoness of Catastrophe",
            1: "Demoness of Apocalypse",
            0: "Demoness",
        },
        "abilities": {
            9: ["stealth", "shadow hiding", "backstab", "light steps", "eagle vision"],
            8: ["inciting riots", "sowing discord", "instigating malice"],
            7: ["gender change to female", "black flames", "frost magic", "mirror substitution"],
            6: ["charm", "spider silk", "seduction", "illusion"],
            5: ["plague", "diseases", "affliction curses"],
            4: ["stone Petrification", "black mirror world", "despair plague"],
            3: ["immortal youth", "mirror resurrection"],
            2: ["large-scale catastrophes", "natural disasters"],
            1: ["apocalypse", "world ruin"],
            0: ["cheek", "primordial demoness", "catastrophe and chaos"],
        },
        "traits": ["witch", "trissy", "tracy", "cheek", "black flames", "mirror substitution", "instigator", "plague"],
    },
    {
        "name": "Hermit",
        "aliases": ["Mystery Pryer", "Mystery Pryer Pathway", "Hermit Pathway"],
        "group": "Demon of Knowledge",
        "sefirot": "Knowledge Moor",
        "ats": "Demon of Knowledge",
        "org": ["Moses Ascetic Order", "Element Dawn"],
        "seqs": {
            9: "Mystery Pryer",
            8: "Melee Scholar",
            7: "Warlock",
            6: "Scrolls Professor",
            5: "Constellations Master",
            4: "Mysticologist",
            3: "Clairvoyant",
            2: "Sage",
            1: "Knowledge Emperor",
            0: "Hermit",
        },
        "abilities": {
            9: ["eyes of mystery prying", "ritual magic", "do as you please"],
            8: ["spell-infused melee", "martial arts magic"],
            7: ["various spells", "alchemy scrolls", "potions"],
            6: ["scribing mystical scrolls", "scroll magic"],
            5: ["starlight cage", "turning into starlight", "constellation magic"],
            4: ["mystical re-enactment", "fairy tale magic", "folklore spells"],
            3: ["distant clairvoyance", "information stream"],
            2: ["pure information lifeform", "mystical knowledge"],
            1: ["turning thoughts to information", "knowledge infusion"],
            0: ["hidden sage", "mysticism knowledge"],
        },
        "traits": ["eyes of mystery prying", "cattleya", "bernadette gustav", "old neil", "hidden sage", "moses ascetic order"],
    },
    {
        "name": "Paragon",
        "aliases": ["Savant", "Savant Pathway", "Paragon Pathway", "Craftsmanship"],
        "group": "Demon of Knowledge",
        "sefirot": "Knowledge Moor",
        "ats": "Demon of Knowledge",
        "org": ["Church of the God of Steam and Machinery", "Machinery Hivemind"],
        "seqs": {
            9: "Savant",
            8: "Archaeologist",
            7: "Appraiser",
            6: "Artisan",
            5: "Astronomer",
            4: "Alchemist",
            3: "Arcane Scholar",
            2: "Knowledge Magister",
            1: "Illuminator",
            0: "Paragon",
        },
        "abilities": {
            9: ["memorizing machinery", "physics mastery", "precise blueprints"],
            8: ["ancient relics identification", "combat mechanics"],
            7: ["appraising sealed artifacts", "identifying characteristics"],
            6: ["forging mystical items", "crafting beyonder artifacts"],
            5: ["starlight cannon", "astronomy mechanics"],
            4: ["life creation", "golems", "chemical synthesis"],
            3: ["arcane technology", "dimensional engines"],
            2: ["natural laws application", "scientific wonders"],
            1: ["civilization advancement", "radiant enlightenment"],
            0: ["stiano", "god of steam and machinery", "essence of technology"],
        },
        "traits": ["artisan", "roselle gustav", "steam", "machinery hivemind", "forging", "stiano", "savant"],
    },
    {
        "name": "Wheel of Fortune",
        "aliases": ["Monster", "Monster Pathway", "Wheel of Fortune Pathway", "Fate"],
        "group": "Key of Light",
        "sefirot": "Key of Light",
        "ats": "Key of Light",
        "org": ["Life School of Thought"],
        "seqs": {
            9: "Monster",
            8: "Robot",
            7: "Lucky One",
            6: "Calamity Priest",
            5: "Winner",
            4: "Misfortune Mage",
            3: "Chaoswalker",
            2: "Soothsayer",
            1: "Snake of Mercury",
            0: "Wheel of Fortune",
        },
        "abilities": {
            9: ["spiritual intuition", "seeing horrors beyond normal sight"],
            8: ["extreme precision", "logical emotionlessness", "calculation"],
            7: ["immense good luck", "passive fortune"],
            6: ["attracting calamities", "disaster manipulation"],
            5: ["accumulating luck", "unbeatable fortune"],
            4: ["inflicting misfortune", "accidents"],
            3: ["chaotic probability", "unpredictable destiny"],
            2: ["prophecy", "divining fate"],
            1: ["restarting fate cycle", "reboot", "reincarnation"],
            0: ["probability", "fate itself", "will auceptin", "ouroboros"],
        },
        "traits": ["spiritual intuition", "luck", "snake of mercury", "will auceptin", "ouroboros", "life school of thought", "ice cream"],
    },
    {
        "name": "Mother",
        "aliases": ["Planter", "Planter Pathway", "Mother Pathway", "Earth Mother"],
        "group": "Goddess of Origin",
        "sefirot": "Brood Hive",
        "ats": "Goddess of Origin",
        "org": ["Church of the Earth Mother", "Harvest Church"],
        "seqs": {
            9: "Planter",
            8: "Doctor",
            7: "Harvest Priest",
            6: "Biologist",
            5: "Druid",
            4: "Classical Alchemist",
            3: "Pallbearer",
            2: "Desolate Matriarch",
            1: "Naturewalker",
            0: "Mother",
        },
        "abilities": {
            9: ["cultivating plants", "weather intuition", "soil sense"],
            8: ["healing wounds", "medical mastery", "anatomy", "surgery"],
            7: ["bumper crops", "rapid plant growth", "abundance"],
            6: ["crossbreeding", "creating new species", "genetic mastery"],
            5: ["summoning natural spirits", "bear/eagle transformation", "earth control"],
            4: ["homunculus alchemy", "reforming flesh"],
            3: ["decay and rebirth", "life cycle"],
            2: ["barren desolation", "giving birth to life"],
            1: ["merging with nature", "forest dominion"],
            0: ["lilith", "earth mother", "reproduction and harvest"],
        },
        "traits": ["frank lee", "healing", "plants", "crossbreeding", "mushroom", "lilith", "earth mother", "doctor"],
    },
    {
        "name": "Moon",
        "aliases": ["Apothecary", "Apothecary Pathway", "Moon Pathway"],
        "group": "Goddess of Origin",
        "sefirot": "Brood Hive",
        "ats": "Goddess of Origin",
        "org": ["Sanguine", "Church of the Earth Mother (partially)"],
        "seqs": {
            9: "Apothecary",
            8: "Beast Tamer",
            7: "Vampire",
            6: "Potions Professor",
            5: "Scarlet Scholar",
            4: "Shaman King",
            3: "High Summoner",
            2: "Life-Giver",
            1: "Beauty Goddess",
            0: "Moon",
        },
        "abilities": {
            9: ["brewing medicine", "herbalism", "treating ailments"],
            8: ["taming animals", "communicating with beasts"],
            7: ["sanguine bloodline", "wings of darkness", "abyss shackles", "moonlight spells"],
            6: ["complex mystical potions", "beyonders potion mastery"],
            5: ["full moon blessing", "crimson moonlight", "bat swarm"],
            4: ["moon paper figurine", "spirit summoning", "blood transformation"],
            3: ["summoning astral creatures", "moon gate"],
            2: ["creating life", "vitality"],
            1: ["supreme beauty", "lunar charm"],
            0: ["crimson moon", "emlyn white", "lilith"],
        },
        "traits": ["emlyn white", "sanguine", "vampire", "apothecary", "potions", "beast tamer", "utravsky", "dolls"],
    },
    {
        "name": "Abyss",
        "aliases": ["Criminal", "Criminal Pathway", "Abyss Pathway"],
        "group": "Father of Devils",
        "sefirot": "Tenebrous World",
        "ats": "Father of Devils",
        "org": ["Blood Sanctify Sect"],
        "seqs": {
            9: "Criminal",
            8: "Unwinged Angel",
            7: "Serial Killer",
            6: "Devil",
            5: "Desire Apostle",
            4: "Demon",
            3: "Blatherer",
            2: "Bloody Archduke",
            1: "Filthy Monarch",
            0: "Abyss",
        },
        "abilities": {
            9: ["weapon proficiency", "criminal instinct", "dark aura"],
            8: ["cold-blooded physique", "poison resistance", "acid/frost skin"],
            7: ["deadly malice", "stealth murder", "brutality"],
            6: ["danger premonition", "sulfur fireball", "filthy language"],
            5: ["igniting desires", "avatar of desire", "emotional corruption"],
            4: ["demonic form", "curse", "malice"],
            3: ["blathering", "mind destruction"],
            2: ["hellfire", "abyssal domain"],
            1: ["filth", "fallen authority"],
            0: ["farbauti", "dark side of the universe", "devil"],
        },
        "traits": ["danger premonition", "devil", "malice", "farbauti", "criminal", "desire apostle", "serial killer"],
    },
    {
        "name": "Chained",
        "aliases": ["Prisoner", "Prisoner Pathway", "Chained Pathway", "Mutant"],
        "group": "Father of Devils",
        "sefirot": "Tenebrous World",
        "ats": "Father of Devils",
        "org": ["Rose School of Thought"],
        "seqs": {
            9: "Prisoner",
            8: "Lunatic",
            7: "Werewolf",
            6: "Zombie",
            5: "Wraith",
            4: "Puppet",
            3: "Disciple of Silence",
            2: "Ancient Bane",
            1: "Abomination",
            0: "Chained",
        },
        "abilities": {
            9: ["picking locks", "restraint", "strong resilience"],
            8: ["insane bursts of power", "pain resistance"],
            7: ["lycanthropy", "wolf transformation", "claws and frost"],
            6: ["rotting corpse strength", "cold immunity", "commanding dead"],
            5: ["shapeshifting into spirit", "mirror blinking", "shriek", "possession"],
            4: ["curse puppet", "controlling targets via dolls"],
            3: ["enforcing silence", "muting beyonder abilities"],
            2: ["ancient curses", "bane domain"],
            1: ["suah", "monstrous corruption"],
            0: ["chained god", "tolzna", "temperance vs indulgence"],
        },
        "traits": ["sharron", "maric", "wraith", "werewolf", "zombie", "rose school of thought", "temperance", "chained"],
    },
    {
        "name": "Black Emperor",
        "aliases": ["Lawyer", "Lawyer Pathway", "Black Emperor Pathway"],
        "group": "The Anarchy",
        "sefirot": "Nation of Disorder",
        "ats": "The Anarchy",
        "org": ["Solomon Empire", "Loen Royalty (secret)", "Intis"],
        "seqs": {
            9: "Lawyer",
            8: "Barbarian",
            7: "Briber",
            6: "Baron of Corruption",
            5: "Mentor of Disorder",
            4: "Earl of the Fallen",
            3: "Frenzied Mage",
            2: "Duke of Entropy",
            1: "Prince of Abolition",
            0: "Black Emperor",
        },
        "abilities": {
            9: ["finding loopholes in rules", "persuasive eloquence", "rhetoric"],
            8: ["physical brute force", "breaking rules by force"],
            7: ["bribery", "weaken enemies", "charm and connect"],
            6: ["distortion", "twisting rules and trajectories"],
            5: ["disorder", "disrupting battlefield order"],
            4: ["exploit", "fallen dominance", "magnifying effects"],
            3: ["rule-breaking magic", "spatial disorder"],
            2: ["entropy", "corrupting physics"],
            1: ["abolition", "stripping beyonder traits"],
            0: ["9 mausoleums", "resurrection if mausoleums remain", "solomon", "roselle", "george iii"],
        },
        "traits": ["distortion", "briber", "loophole", "9 mausoleums", "george iii", "solomon", "roselle gustav", "black emperor"],
    },
    {
        "name": "Justiciar",
        "aliases": ["Arbiter", "Arbiter Pathway", "Justiciar Pathway"],
        "group": "The Anarchy",
        "sefirot": "Nation of Disorder",
        "ats": "The Anarchy",
        "org": ["MI9", "Augustus Family", "Castiya Family", "Tudor Empire (fragment)"],
        "seqs": {
            9: "Arbiter",
            8: "Sheriff",
            7: "Interrogator",
            6: "Judge",
            5: "Disciplinary Paladin",
            4: "Imperative Mage",
            3: "Chaos Hunter",
            2: "Balancer",
            1: "Hand of Order",
            0: "Justiciar",
        },
        "abilities": {
            9: ["authoritative presence", "deterrence", "order instinct"],
            8: ["tracking within jurisdiction", "law enforcement"],
            7: ["psychic piercing", "truth interrogation", "whip of mind"],
            6: ["jurisdiction area", "imposing prohibitions", "here it is forbidden"],
            5: ["punishment", "retribution against rule breakers"],
            4: ["exile", "imprisonment", "imperative order"],
            3: ["hunting disorder", "suppression"],
            2: ["balancing powers", "equality domain"],
            1: ["establishing world rules", "law authority"],
            0: ["trunsoest", "order and law", "xio derecha"],
        },
        "traits": ["xio derecha", "psychic piercing", "prohibition", "arbiter", "sheriff", "judge", "trunsoest"],
    },
]

# Core canonical Q&A covering all 8 Volumes (Ch. 1 - Ch. 1394) + worldbuilding
BOOK1_QA: List[Tuple[str, str]] = [
    # --- Volume 1: Clown (Tingen, Ch. 1-213) ---
    ("What is the protagonist's real name before transmigration in Lord of the Mysteries?", "Zhou Mingrui"),
    ("What is the name of the protagonist's identity in the world of Lord of the Mysteries?", "Klein Moretti"),
    ("Which Beyonder pathway does Klein Moretti walk?", "The Fool Pathway (Seer Pathway)"),
    ("What happened during Zhou Mingrui's transmigration ritual in Tingen?", "A four-step counterclockwise luck enhancement ritual reciting the Celestial Worthy's honorific name"),
    ("What words did Zhou Mingrui chant during the luck enhancement ritual?", "The Immortal Lord of Heaven and Earth for Blessings; The Sky Lord of Heaven and Earth for Blessings"),
    ("Which university did the original Klein Moretti graduate from?", "Khoy University"),
    ("What academic subject did the original Klein Moretti study at Khoy University?", "History"),
    ("What was the name of the ancient notebook that led to Klein Moretti's original death?", "The Antigonus Family Notebook"),
    ("Who were Klein Moretti's two friends who died over the Antigonus Family Notebook?", "Welch McGovern and Naya"),
    ("Who are Klein Moretti's siblings in Tingen City?", "Benson Moretti and Melissa Moretti"),
    ("What is the name of Klein Moretti's sister?", "Melissa Moretti"),
    ("What is the name of Klein Moretti's older brother?", "Benson Moretti"),
    ("What cover company did the Tingen Nighthawks operate behind?", "Blackthorn Security Company"),
    ("Which street was Blackthorn Security Company located on?", "Zouteland Street"),
    ("Which official Beyonder team in Tingen City did Klein join?", "Nighthawks"),
    ("Who was the Captain of the Tingen City Nighthawks?", "Dunn Smith"),
    ("Which orthodox deity do the Nighthawks serve?", "Evernight Goddess"),
    ("Why did Old Neil lose control and have to be put down in Tingen?", "He tried using hidden ritual magic to resurrect his dead fiancee Celeste"),
    ("Who was the Hidden Sage's corrupted teacher to Old Neil in Mystery Pryer?", "The Hidden Sage"),
    ("Which woman did Dunn Smith secretly love among the Tingen Nighthawks?", "Daly Simone"),
    ("What grade Sealed Artifact was the Antigonus Puppet in Ray Bieber's possession?", "Sealed Artifact 2-049"),
    ("Which Nighthawk had a parasitic Sequence 1 Worm of Time hidden inside him in Tingen?", "Leonard Mitchell"),
    ("What is the name of the Sequence 1 Marauder angel parasitizing Leonard Mitchell?", "Pallez Zoroast"),
    ("Who orchestrated the True Creator's descent plot in Tingen City using Megose?", "Ince Zangwill"),
    ("Which Grade 0 Sealed Artifact did Ince Zangwill steal from Saint Samuel Cathedral?", "0-08 (Quill of Alzuhod)"),
    ("What is the Sealed Artifact 0-08?", "Quill of Alzuhod"),
    ("What special power does the Quill of Alzuhod (0-08) possess?", "Everything written as a story with it manifests into reality if logically plausible"),
    ("What caused the True Creator's spawn inside Megose to fail to descend in Tingen?", "Dunn Smith sacrificed his own heart with Saint Selena's Ashes while Klein pierced it"),
    ("How did Klein Moretti resurrect after dying in the Battle of Tingen?", "The mysterious gray fog (Sefirah Castle) revived him as a miracle of transmigration"),
    ("What did Klein do as a Clown at Tingen's circus before leaving his family behind?", "He silently handed a chrysanthemum flower to Melissa and Benson before departing"),

    # --- Volume 2: Faceless (Backlund, Ch. 214-482) ---
    ("What is Klein's identity as a detective in Backlund?", "Sherlock Moriarty"),
    ("What was the address of Sherlock Moriarty's rented house in Backlund?", "15 Minsk Street"),
    ("What was the name of the cat Sherlock Moriarty cared for in Backlund?", "Brody"),
    ("Who was Sherlock Moriarty's lawyer neighbor and friend in Backlund?", "Jurgen Cooper"),
    ("What calling card did Klein leave on Lanevus's corpse after killing him in Backlund?", "Tarot cards"),
    ("Which organization did Sharron and Maric oppose after splitting from the Chained pathway's Indulgence faction?", "Rose School of Thought"),
    ("What philosophy do Sharron and Maric follow as Mutant/Chained Beyonders?", "Temperance (Tempered restraint against desire)"),
    ("What alias did Klein use when liberating kidnapped girls from Capim?", "Hero Bandit Black Emperor"),
    ("Who was the immortal amnesiac history professor who gave Klein a copper whistle?", "Azik Eggers"),
    ("Whose son was Azik Eggers in the Fourth Epoch?", "Death (Salinger)"),
    ("What Beyonder identity does the baby boy Will Auceptin hold?", "Snake of Mercury (Sequence 1 of the Wheel of Fortune pathway)"),
    ("What dessert does Will Auceptin love eating the most?", "Ice cream"),
    ("What species and Church did Emlyn White belong to when he first joined the Tarot Club?", "Sanguine (Vampire) trapped in the Harvest Church"),
    ("Who was the gentle giant priest of the Harvest Church watching over Emlyn White?", "Father Utravsky"),
    ("What is the name of Audrey Hall's golden retriever who swallowed a Spectator potion?", "Susie"),
    ("Which Royal Prince of Loen collaborated with Demoness Trissy and Ince Zangwill?", "Prince Edessak Augustus"),
    ("Who caused the Great Smog of Backlund using Despair Plague and air pollution?", "King George III's faction with the Demoness Sect and Ince Zangwill"),
    ("Which poor elderly man dreamed of eating smoked bacon right before dying in the Great Smog of Backlund?", "Old Kohler"),

    # --- Volume 3: Traveler (Sonia Sea & Adventure, Ch. 483-732) ---
    ("What is Klein's identity as a crazy adventurer in the Sonia Sea?", "Gehrman Sparrow"),
    ("What mystical gun did Gehrman Sparrow commonly wield?", "Death Knell"),
    ("Which grazing leather glove artifact did Klein loot from Senor/Backlund and carry as Gehrman Sparrow?", "Creeping Hunger"),
    ("What special ability does the Mystical Item Creeping Hunger have?", "It grazes souls and uses the Beyonder powers of devoured targets, requiring regular human flesh/souls"),
    ("Who became Gehrman Sparrow's loyal Pirate/Assistant after their failed ambush at Bansy Harbor?", "Blazing Danitz"),
    ("Who was Vice Admiral Iceberg, captain of the Golden Dream?", "Edwina Edwards"),
    ("Which island city in the Rorsted Archipelago is called the City of Generosity?", "Bayam"),
    ("Which dying Sea God did Klein pretend to succeed in Bayam to claim the Sea God Scepter?", "Sea God Kalvetua"),
    ("Which magical sealed book trapped Giant Groselle, Elf Siatas, and Mobet Zoroast inside?", "Groselle's Travels"),
    ("Which Sequence 0 dragon created Groselle's Travels?", "Ankewelt (Dragon of Imagination)"),
    ("Who is Klein's terrifying messenger who carries four blonde red-eyed heads?", "Reinette Tinekerr"),
    ("What price did Reinette Tinekerr demand for delivering each letter?", "One gold coin per delivery"),
    ("Who was the Queen Mystic and daughter of Emperor Roselle Gustav?", "Bernadette Gustav"),
    ("Who were the Four Kings of the Five Seas?", "Nast Solomon, Reinette Tinekerr, Queen Mystic Bernadette, and King of Immortality Agalito"),
    ("Who is known as the Mushroom King for bizarre crossbreeding experiments on the Future?", "Frank Lee"),
    ("What did Klein need to hear in the Sonia Sea to complete the Sequence 5 Marionettist ritual?", "A mermaid's singing"),
    ("Who was the famously unlucky treasure-hunter Hunter who survived alongside Gehrman Sparrow?", "Anderson Hood"),

    # --- Volume 4: Undying (Backlund Tycoon & Ince Zangwill's End, Ch. 733-946) ---
    ("What is Klein's identity as a wealthy tycoon in Backlund?", "Dwayne Dantes"),
    ("Which street was Dwayne Dantes's mansion located on in Backlund?", "160 Boklund Street"),
    ("Who was Dwayne Dantes's loyal valet in Backlund?", "Richardson"),
    ("Which church in Backlund held Saint Samuel Cathedral and its Chanis Gate?", "Church of the Evernight Goddess"),
    ("Where did Ince Zangwill die to Klein Moretti, Leonard Mitchell, and Daly Simone?", "East Balam (Southern Continent)"),
    ("How did Daly Simone die right after helping kill Ince Zangwill?", "Lost control after over-exhausting her Spirit Medium powers, sharing one last dance with Dunn's spirit"),
    ("Who arrived at Ince Zangwill's battlefield immediately after his death to reclaim 0-08?", "Adam"),
    ("What main Sequence 4 Beyonder characteristic did Klein use to advance to Bizarro Sorcerer?", "The Bizarro Sorcerer characteristic purified from Panatiya / Hornacis / Ince's battle"),

    # --- Volume 5: Red Priest (World War & George III, Ch. 947-1150) ---
    ("What distinguishing accessory does Amon famously wear?", "A crystal monocle over his right eye"),
    ("Which eye does Amon wear his crystal monocle on?", "Right eye"),
    ("Who are the two sons of the Ancient Sun God who became Kings of Angels?", "Adam and Amon"),
    ("Why did King George III construct nine secret mausoleums across the Loen Kingdom?", "To perform the Black Emperor Sequence 0 Apotheosis Ritual"),
    ("How did Klein Moretti ruin King George III's Black Emperor apotheosis?", "Destroyed the secret mausoleums during the ceremony with the Tarot Club and allies"),
    ("What happens if a Black Emperor is killed while at least one of their nine mausoleums survives?", "They can revive from the surviving order and mausoleums"),
    ("Which Sequence 3 ritual did Klein complete by breaking free of historical stagnation with Zaratul/Amon nearby?", "Scholar of Yore (separating from reality for at least 300 years of history)"),
    ("Where did Amon kidnap Klein right after George III's death to trap him and hunt Sefirah Castle?", "Chernobyl in the Forsaken Land of the Gods"),

    # --- Volume 6: Lightseeker (Forsaken Land of the Gods, Ch. 1151-1266) ---
    ("What secret about Earth's past was revealed when Klein saw the ruins of Chernobyl?", "The First Epoch was modern Earth, and the Forsaken Land is the shattered former Eastern Continent"),
    ("What hung inside the gray fog above Sefirah Castle alongside Zhou Mingrui?", "Transparent light cocoons holding people from the modern pre-cataclysm era (including Roselle and Amanises)"),
    ("Which City of Silver Chief sacrificed himself to open the Giant King's Court doors to sunlight?", "Colin Iliad"),
    ("What were Chief Colin Iliad's dying words upon finally seeing sunlight outside the Forsaken Land?", "Light was the meaning to everything"),
    ("Who betrayed and feasted upon the Ancient Sun God at the end of the Third Epoch?", "Leodero (Lord of Storms), Aucuses (Eternal Sun), and Herabergen (God of Wisdom)"),
    ("Which secret organization did Sasrir, Ouroboros, Medici, Evernight, and Amon form to orchestrate the Ancient Sun God's rebirth?", "Rose Redemption"),
    ("Which Sequence 0 Goddess secretly usurped the Omebella identity of Giant King Aurmir's daughter?", "Earth Mother Lilith"),
    ("What is the name of the isolated city in the Forsaken Land of the Gods where Derrick Berg lived?", "City of Silver"),

    # --- Volume 7: The Hanged Man (Merlin Hermes & Utopia, Ch. 1267-1353) ---
    ("What is Klein's identity as a wandering miracle magician?", "Merlin Hermes"),
    ("What is the name of the Grade 0 Wishing Lamp wielded by Merlin Hermes?", "0-05 (Magic Wishing Lamp)"),
    ("Which Great Old One is sealed inside the Magic Wishing Lamp (0-05)?", "The Genie / Son of Chaos (Indefinable Mist)"),
    ("What was the name of the marionette town Klein built in the Backlund outskirts for his Miracle Invoker ritual?", "Utopia"),
    ("Who wrote the Roselle Diary that only Klein can read?", "Emperor Roselle Gustav (Huang Tao)"),
    ("Why could only Klein read Emperor Roselle's secret diary?", "It was written in Simplified Chinese"),
    ("Where was Emperor Roselle Gustav sealed after being corrupted on the Crimson Moon?", "Inside his Black Emperor Mausoleum on Primordial Island"),
    ("Which Outer Deity corrupted Emperor Roselle when he explored the Crimson Moon?", "Mother Goddess of Depravity"),
    ("What famous warning did Roselle write in his diary regarding the moon?", "Beware of the Moon"),

    # --- Volume 8: The Fool (Apotheosis, Sefirah Castle Showdown & Slumber, Ch. 1354-1394) ---
    ("Which ancient Sequence 1 Attendant of Mysteries did Klein slay in Foggy Town to claim his characteristic?", "Zaratul"),
    ("Who fused with the True Creator in Volume 8 to reclaim the Chaos Sea?", "Adam"),
    ("What was the core requirement of The Fool's Sequence 0 Apotheosis Ritual?", "Fooling time, history, or fate once (changing the perception of history across the world)"),
    ("Who sacrificed himself to free the Abraham Family from the Full Moon curse before Amon stole his Sequence 0?", "Mr. Door (Bethel Abraham)"),
    ("Which two Sequence 0 pathways did Amon simultaneously hold during the final battle in Sefirah Castle?", "Error and Door"),
    ("How did Klein Moretti defeat Dual-Pathway True God Amon in the final battle?", "Willingly awoke the Celestial Worthy's will more deeply than Amon dared and Grafted a Supernova onto Amon"),
    ("Why did Klein enter deep slumber in Sefirah Castle at the end of Book 1?", "To resist and suppress the awakening will of the Celestial Worthy of Heaven and Earth"),
    ("Which final gesture concluded Book 1 of Lord of the Mysteries after Klein's slumber?", "A tentacle protruding from a door playfully gave a high-five to Melissa's niece"),

    # --- Tarot Club Codenames & Members ---
    ("What is the name of the secret organization founded by Klein Moretti?", "The Tarot Club"),
    ("What is the palace above the gray fog called?", "Sefirah Castle"),
    ("What honorific name points to The Fool?", "The Fool that doesn't belong to this era; The Mysterious Ruler above the Gray Fog; The King of Yellow and Black who wields good luck"),
    ("What is Audrey Hall's codename in the Tarot Club?", "Justice"),
    ("What is Alger Wilson's codename in the Tarot Club?", "The Hanged Man"),
    ("What is Derrick Berg's codename in the Tarot Club?", "The Sun"),
    ("What is Fors Wall's codename in the Tarot Club?", "The Magician"),
    ("What is Emlyn White's codename in the Tarot Club?", "The Moon"),
    ("What is Cattleya's codename in the Tarot Club?", "The Hermit"),
    ("What is Leonard Mitchell's codename in the Tarot Club?", "The Star"),
    ("What is Xio Derecha's codename in the Tarot Club?", "Judgement"),
    ("Which Tarot Club member walks the Spectator (Visionary) pathway?", "Audrey Hall (Miss Justice)"),
    ("Which Tarot Club member walks the Sailor (Tyrant) pathway?", "Alger Wilson (The Hanged Man)"),
    ("Which Tarot Club member walks the Bard (Sun) pathway?", "Derrick Berg (The Sun)"),
    ("Which Tarot Club member walks the Apprentice (Door) pathway?", "Fors Wall (The Magician)"),
    ("Which Tarot Club member walks the Moon (Apothecary) pathway?", "Emlyn White (The Moon)"),
    ("Which Tarot Club member walks the Mystery Pryer (Hermit) pathway?", "Cattleya (The Hermit)"),
    ("Which Tarot Club member walks the Sleepless (Darkness) pathway?", "Leonard Mitchell (The Star)"),
    ("Which Tarot Club member walks the Arbiter (Justiciar) pathway?", "Xio Derecha (Judgement)"),

    # --- Cosmology, Law, Currencies, Organizations ---
    ("What is the golden rule for digesting Beyonder potions without losing control?", "The Acting Method"),
    ("What are the two fundamental Beyonder laws governing potions and madness?", "The Law of Beyonder Characteristics Conservation and the Law of Beyonder Characteristics Indestructibility"),
    ("How many standard Beyonder pathways exist on Earth in Lord of the Mysteries?", "22 pathways"),
    ("Which two Great Old Ones are the Three Pillars of the Universe alongside Mother Goddess of Depravity?", "Lord of the Mysteries and God Almighty"),
    ("Which Sefirah corresponds to the Fool, Error, and Door pathways?", "Sefirah Castle"),
    ("Which Sefirah corresponds to the Visionary, Tyrant, Sun, White Tower, and Hanged Man pathways?", "Chaos Sea"),
    ("Which Sefirah corresponds to Darkness, Death, and Twilight Giant pathways?", "River of Eternal Darkness"),
    ("Which Sefirah corresponds to Red Priest and Demoness pathways?", "City of Calamity"),
    ("Which Sefirah corresponds to Hermit and Paragon pathways?", "Knowledge Moor"),
    ("Which Sefirah corresponds to the Wheel of Fortune (Monster) pathway?", "Key of Light"),
    ("Which Sefirah corresponds to the Mother and Moon pathways?", "Brood Hive"),
    ("Which Sefirah corresponds to the Abyss and Chained pathways?", "Tenebrous World"),
    ("Which Sefirah corresponds to the Black Emperor and Justiciar pathways?", "Nation of Disorder"),
    ("What is the currency system used in the Loen Kingdom?", "Gold Pounds, Soli, and Pence"),
    ("How many Soli make one Gold Pound in the Loen Kingdom?", "20 Soli"),
    ("How many Pence make one Soli in the Loen Kingdom?", "12 Pence"),
    ("What is the name of the official Beyonder organization of the Church of the Lord of Storms?", "Mandated Punishers"),
    ("What is the name of the official Beyonder organization of the Church of the God of Steam and Machinery?", "Machinery Hivemind"),
    ("What is the name of the official Beyonder organization of the Church of the Eternal Blazing Sun?", "The Inquisition"),
    ("What secret organization worships the True Creator?", "Aurora Order"),
    ("What secret organization was originally founded by Ancient Sun God Adam as a spectator conspiracy?", "Twilight Hermit Order"),
    ("What secret organization guards ancient Fool / Seer pathway secrets and Zaratul's lineage?", "Secret Order"),
    ("Which Sealed Artifact is a white bone mask that traps or reflects gaze/spiritual influence?", "0-02 (Trunsoest Brass Book) / 3-0782 (Mutant Emblem)"),
    ("What is Sealed Artifact 0-02?", "The Trunsoest Brass Book"),
    ("What happens in the five Epochs of LOTM history?", "First Epoch Modern Collapse, Second Epoch Ancient Gods, Third Epoch Cataclysm & ASG, Fourth Epoch Four Emperors War, Fifth Epoch Iron & Steam"),
]


def generate_novel_qa() -> List[Dict[str, str]]:
    """Build deterministic Q&As for all 22 pathways x 10 sequences, abilities, Sefirot, & Book 1 lore."""
    entries: List[Dict[str, str]] = []
    for pw in PATHWAYS:
        pname = str(pw["name"])
        seq9 = pw["seqs"][9]  # type: ignore[index]
        display_pw = f"{pname} Pathway" if pname == seq9 else f"{pname} ({seq9}) Pathway"
        for seq_num, potion in pw["seqs"].items():  # type: ignore[attr-defined]
            entries.append({
                "q": f"What is the Sequence {seq_num} potion name of the {display_pw}?",
                "a": str(potion),
            })
            entries.append({
                "q": f"Which Beyonder pathway contains Sequence {seq_num} {potion}?",
                "a": display_pw,
            })
        for seq_num, ab_list in pw["abilities"].items():  # type: ignore[attr-defined]
            potion = pw["seqs"][seq_num]  # type: ignore[index]
            if ab_list:
                entries.append({
                    "q": f"Which ability is strongly associated with a Sequence {seq_num} {potion}?",
                    "a": ab_list[0].title(),
                })
        entries.append({
            "q": f"Which Sefirah corresponds to the {display_pw}?",
            "a": str(pw["sefirot"]),
        })
        entries.append({
            "q": f"Which Great Old One group does the {display_pw} belong to?",
            "a": str(pw["ats"]),
        })
    for q_txt, a_txt in BOOK1_QA:
        entries.append({"q": q_txt, "a": a_txt})
    return entries


def _similarity_text(a: str, b: str) -> float:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        shorter = min(len(na), len(nb))
        longer = max(len(na), len(nb))
        if shorter >= 4 and shorter / max(1, longer) >= 0.45:
            return 0.90
    ta, tb = set(na.split()), set(nb.split())
    inter = len(ta & tb)
    f1 = (2.0 * inter) / max(1, len(ta) + len(tb))
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    return 0.55 * f1 + 0.45 * seq


def _build_option_profiles() -> List[Tuple[str, set[str], int, str]]:
    """Precompute (potion_norm, tokens, seq_num, pathway_name) for fast distractor checks."""
    out = []
    for pw in PATHWAYS:
        pname = str(pw["name"])
        for seq_num, potion in pw["seqs"].items():  # type: ignore[attr-defined]
            out.append((norm_text(str(potion)), _toks(str(potion)), int(seq_num), pname))
    return out


_POTION_PROFILES = _build_option_profiles()


def _detect_question_target(qn: str, q_toks: set[str]) -> Tuple[Optional[int], List[Dict[str, object]]]:
    """Identify specific Sequence number (0..9) and referenced pathways mentioned in the question."""
    m = _SEQ_NUM_RE.search(qn)
    q_seq = int(m.group(1)) if m else None
    matched_pws: List[Dict[str, object]] = []
    for pw in PATHWAYS:
        hit = False
        for al in [pw["name"], *pw["aliases"]]:  # type: ignore[misc]
            if norm_text(str(al)) in qn and len(norm_text(str(al))) >= 3:
                hit = True
                break
        if not hit:
            for s_num, pot in pw["seqs"].items():  # type: ignore[attr-defined]
                pn = norm_text(str(pot))
                if len(pn) >= 5 and re.search(rf"\b{re.escape(pn)}\b", qn):
                    hit = True
                    if q_seq is None:
                        q_seq = int(s_num)
                    break
        if hit:
            matched_pws.append(pw)
    return q_seq, matched_pws


def score_canon_options(question: str, options: List[str]) -> List[Tuple[float, str]]:
    """Score 4 options purely from full-novel LOTM canon rules & entity elimination."""
    qn = norm_text(question)
    q_toks = set(qn.split())
    q_seq, matched_pws = _detect_question_target(qn, q_toks)
    opt_norms = [norm_text(o) for o in options]
    scores = [0.0] * len(options)
    reasons = ["canon_none"] * len(options)

    def bump(idx: int, val: float, why: str) -> None:
        scores[idx] += val
        if reasons[idx] == "canon_none" or abs(val) >= 0.4:
            reasons[idx] = why

    # 1. Pathway / Sequence potion / Ability structural matching
    asking_pathway = ("pathway" in q_toks)
    asking_sefirot = any(w in qn for w in ("sefirah", "sefirot", "palace", "fog"))
    asking_ability = any(w in qn for w in ("ability", "power", "powers", "skill", "trait", "associated", "perform", "grant", "advancing"))
    asking_potion = any(w in qn for w in ("potion", "sequence", "called", "name")) and not asking_pathway and not asking_ability

    if matched_pws:
        matched_names = {str(p["name"]) for p in matched_pws}
        for i, on in enumerate(opt_norms):
            if not on:
                continue
            otoks = set(on.split())

            # Check if option matches any target pathway's potion, pathway alias, sefirot, or ability
            best_pos = 0.0
            best_why = ""
            for pw in matched_pws:
                if asking_sefirot:
                    s_sim = _similarity_text(on, str(pw["sefirot"]))
                    if s_sim >= 0.65:
                        best_pos = max(best_pos, s_sim * 1.4)
                        best_why = f"canon_sefirot:{pw['sefirot']}"
                if asking_pathway:
                    for al in [pw["name"], *pw["aliases"]]:  # type: ignore[misc]
                        p_sim = _similarity_text(on, str(al))
                        if p_sim >= 0.55:
                            best_pos = max(best_pos, p_sim * 1.35)
                            best_why = f"canon_pathway:{pw['name']}"
                # Sequence potion matching
                if q_seq is not None and q_seq in pw["seqs"]:  # type: ignore[operator]
                    target_pot = str(pw["seqs"][q_seq])  # type: ignore[index]
                    pot_sim = _similarity_text(on, target_pot)
                    if pot_sim >= 0.65 and not asking_ability:
                        best_pos = max(best_pos, pot_sim * 1.45)
                        best_why = f"canon_seq{q_seq}:{target_pot}"
                    for ab in pw["abilities"].get(q_seq, []):  # type: ignore[attr-defined]
                        ab_sim = _similarity_text(on, ab)
                        ab_toks = _toks(ab)
                        overlap = len(otoks & ab_toks) / max(1, len(ab_toks))
                        sc_ab = max(ab_sim, overlap * 0.92 if overlap >= 0.5 else 0.0)
                        if sc_ab >= 0.50:
                            best_pos = max(best_pos, 1.30 * sc_ab + (0.25 if asking_ability else 0.0))
                            best_why = f"canon_ability:seq{q_seq}_{pw['name']}"
                else:
                    # Any sequence ability in this pathway
                    for s_num, ab_list in pw["abilities"].items():  # type: ignore[attr-defined]
                        for ab in ab_list:
                            ab_toks = _toks(ab)
                            overlap = len(otoks & ab_toks) / max(1, len(ab_toks))
                            sc_ab = max(_similarity_text(on, ab), overlap * 0.85 if overlap >= 0.5 else 0.0)
                            if sc_ab >= 0.55:
                                best_pos = max(best_pos, 0.95 * sc_ab)
                                best_why = f"canon_pw_ability:{pw['name']}"
                for tr in pw["traits"]:  # type: ignore[attr-defined]
                    if norm_text(str(tr)) in on or _similarity_text(on, str(tr)) >= 0.72:
                        best_pos = max(best_pos, 0.75)
                        if not best_why:
                            best_why = f"canon_trait:{pw['name']}"

            if best_pos > 0:
                bump(i, best_pos, best_why)

            # Cross-pathway / wrong-sequence distractor elimination
            for pw2 in PATHWAYS:
                p2name = str(pw2["name"])
                # Check if option uniquely belongs to another pathway's ability
                for s2, ab_list2 in pw2["abilities"].items():  # type: ignore[attr-defined]
                    for ab2 in ab_list2:
                        ab2n = norm_text(ab2)
                        if len(ab2n) >= 6 and (ab2n == on or _similarity_text(on, ab2n) >= 0.78):
                            is_same_target = (p2name in matched_names) and (q_seq is None or s2 == q_seq)
                            if not is_same_target:
                                bump(i, -0.45, f"distractor:{p2name}_seq{s2}")
                # Check wrong potion name when asking for specific q_seq
                if asking_potion and q_seq is not None:
                    for p_norm2, _, s_pot2, pn2 in _POTION_PROFILES:
                        if on == p_norm2 and (pn2 not in matched_names or s_pot2 != q_seq):
                            bump(i, -0.50, f"wrong_potion:{pn2}_s{s_pot2}")

    # 2. General BOOK1_QA IDF-weighted forward & bidirectional Top-2 evidence accumulation
    q_key = _stem_toks(question) - _LORE_STOPWORDS

    def _idf(tok: str) -> float:
        return _BOOK1_IDF.get(tok, _BOOK1_IDF_DEF)

    def _idf_sum(toks: set[str]) -> float:
        return sum(_idf(t) for t in toks)

    def _idf_norm_sq(toks: set[str]) -> float:
        return sum(_idf(t) ** 2 for t in toks)

    q_idf_sq = max(1e-9, _idf_norm_sq(q_key))
    q_idf_tot = max(1e-9, _idf_sum(q_key))

    opt_keys = [_stem_toks(o) - _LORE_STOPWORDS for o in options]
    opt_idf_tots = [max(1e-9, _idf_sum(ok)) for ok in opt_keys]
    opt_evidences: List[Dict[int, Tuple[float, str]]] = [{} for _ in options]

    for r_idx, (q_ref, a_ref, qr_toks, ar_toks, fact_toks, qr_idf_sq) in enumerate(_BOOK1_INDEX):
        shared_q = q_key & qr_toks
        q_sim_txt = _similarity_text(qn, q_ref)
        q_idf_cos = sum(_idf(t) ** 2 for t in shared_q) / math.sqrt(q_idf_sq * qr_idf_sq) if shared_q else 0.0
        q_idf_sim = max(q_idf_cos, q_sim_txt * 0.85) if (len(shared_q) >= 2 or q_sim_txt >= 0.52) else 0.0

        if q_idf_sim >= 0.25:
            a_norm = norm_text(a_ref)
            ar_idf_tot = max(1e-9, _idf_sum(ar_toks))
            for i, on in enumerate(opt_norms):
                if not on:
                    continue
                ok = opt_keys[i]
                inter_oa = ok & ar_toks
                tok_score = 0.0
                if len(inter_oa) >= 2:
                    inter_w = _idf_sum(inter_oa)
                    opt_idf_rec = inter_w / opt_idf_tots[i]
                    opt_idf_f1 = (2.0 * inter_w) / (opt_idf_tots[i] + ar_idf_tot)
                    tok_score = 0.65 * opt_idf_rec + 0.35 * opt_idf_f1
                a_match = max(_similarity_text(on, a_norm), tok_score)
                if a_match >= 0.48:
                    val = q_idf_sim * a_match * 1.45
                    prev = opt_evidences[i].get(r_idx)
                    if prev is None or val > prev[0]:
                        opt_evidences[i][r_idx] = (val, f"novel_lore:{a_ref[:24]}")

        # Bidirectional clue lookup across (q_ref | a_ref)
        shared_fact = q_key & fact_toks
        if len(shared_fact) >= 2:
            q_fact_rec = _idf_sum(shared_fact) / q_idf_tot
            for i, on in enumerate(opt_norms):
                ok = opt_keys[i]
                if not on or not ok:
                    continue
                inter_of = ok & fact_toks
                if not inter_of or not (inter_of - q_key):
                    continue
                opt_in_fact = _idf_sum(inter_of) / opt_idf_tots[i]
                if opt_in_fact >= 0.70:
                    val_rev = q_fact_rec * opt_in_fact * 1.15
                    prev = opt_evidences[i].get(r_idx)
                    if prev is None or val_rev > prev[0]:
                        opt_evidences[i][r_idx] = (val_rev, f"novel_rev:{options[i][:24]}")

    for i in range(len(options)):
        if not opt_evidences[i]:
            continue
        ranked = sorted(opt_evidences[i].values(), key=lambda t: t[0], reverse=True)
        ev_score = ranked[0][0] + (0.35 * ranked[1][0] if len(ranked) >= 2 else 0.0)
        if ev_score > scores[i]:
            scores[i] = ev_score
            reasons[i] = ranked[0][1]

    return list(zip(scores, reasons))


def _build_book1_idf() -> Tuple[Dict[str, float], float, List[Tuple[str, str, set[str], set[str], set[str], float]]]:
    df: Dict[str, int] = {}
    docs: List[Tuple[str, str, set[str], set[str], set[str]]] = []
    for q_ref, a_ref in BOOK1_QA:
        qr_toks = _stem_toks(q_ref) - _LORE_STOPWORDS
        ar_toks = _stem_toks(a_ref) - _LORE_STOPWORDS
        fact_toks = qr_toks | ar_toks
        docs.append((q_ref, a_ref, qr_toks, ar_toks, fact_toks))
        for t in fact_toks:
            df[t] = df.get(t, 0) + 1
    n_docs = len(docs)
    idf_map = {t: math.log((n_docs + 1.0) / (cnt + 1.0)) + 1.0 for t, cnt in df.items()}
    idf_def = math.log((n_docs + 1.0) / 1.0) + 1.0
    indexed: List[Tuple[str, str, set[str], set[str], set[str], float]] = []
    for q_ref, a_ref, qr_toks, ar_toks, fact_toks in docs:
        qr_sq = max(1e-9, sum(idf_map.get(t, idf_def) ** 2 for t in qr_toks))
        indexed.append((q_ref, a_ref, qr_toks, ar_toks, fact_toks, qr_sq))
    return idf_map, idf_def, indexed


_BOOK1_IDF, _BOOK1_IDF_DEF, _BOOK1_INDEX = _build_book1_idf()
