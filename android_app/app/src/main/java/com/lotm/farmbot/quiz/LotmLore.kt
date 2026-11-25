package com.lotm.farmbot.quiz

import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

data class PathwaySpec(
    val name: String,
    val aliases: List<String>,
    val sefirot: String,
    val ats: String,
    val seqs: Map<Int, String>,
    val abilities: Map<Int, List<String>>,
    val traits: List<String>,
)

object LotmLore {
    private val NON_ALNUM_RE = Regex("[^a-z0-9\\s]+")
    private val SEQ_NUM_RE = Regex("\\b(?:sequence|seq\\.?)\\s*([0-9])\\b", RegexOption.IGNORE_CASE)
    private val HYPHEN_CODE_RE = Regex("\\b[a-z0-9]+(?:-[a-z0-9]+)+\\b")
    private val NEGATE_RE = Regex("\\b(?:not|never|except|incorrect|false|wrong|least)\\b", RegexOption.IGNORE_CASE)
    private val NOT_ONLY_RE = Regex("\\bnot\\s+only\\b", RegexOption.IGNORE_CASE)

    private val IRREG_STEMS = mapOf(
        "awoke" to "awaken",
        "awakened" to "awaken",
        "awakening" to "awaken",
        "slew" to "slay",
        "slain" to "slay",
        "stole" to "steal",
        "stolen" to "steal",
        "forged" to "forge",
        "grazed" to "graze",
        "grazes" to "graze",
        "grazing" to "graze",
        "grafted" to "graft",
        "grafting" to "graft",
        "wielded" to "wield",
        "died" to "die",
        "dying" to "die",
        "defeated" to "defeat",
        "created" to "create",
        "built" to "build",
        "founded" to "found",
        "wore" to "wear",
        "wearing" to "wear",
        "chose" to "choose",
        "chosen" to "choose",
        "knew" to "know",
        "known" to "know",
        "wrote" to "write",
        "written" to "write",
    )

    private val LORE_STOPWORDS = setOf(
        "a", "ability", "allow", "allowed", "allows", "an", "and", "are", "artifact", "as",
        "at", "be", "been", "by", "called", "commonly", "containing", "did", "do", "does",
        "during", "famous", "for", "from", "grade", "her", "his", "how", "identity", "in",
        "inside", "into", "is", "item", "main", "most", "mystical", "name", "of", "on",
        "one", "onto", "or", "other", "others", "outside", "over", "pathway", "sequence", "that",
        "the", "their", "these", "this", "through", "to", "use", "used", "was", "were",
        "what", "when", "where", "which", "while", "who", "whom", "whose", "why", "with",
    )

    val PATHWAYS: List<PathwaySpec> = listOf(
        PathwaySpec(
            name = "Fool",
            aliases = listOf("Seer", "Seer Pathway", "Fool Pathway", "The Fool"),
            sefirot = "Sefirah Castle",
            ats = "Lord of the Mysteries",
            seqs = mapOf(9 to "Seer", 8 to "Clown", 7 to "Magician", 6 to "Faceless", 5 to "Marionettist", 4 to "Bizarro Sorcerer", 3 to "Scholar of Yore", 2 to "Miracle Invoker", 1 to "Attendant of Mysteries", 0 to "Fool"),
            abilities = mapOf(
                9 to listOf("divination", "spirit vision", "danger intuition", "cogitation"),
                8 to listOf("agile body", "paper dagger", "balance", "facial expression control", "acrobatics"),
                7 to listOf("flaming jump", "air bullet", "paper figurine substitutes", "damage transfer", "illusion", "water breathing", "drawing paper as weapons"),
                6 to listOf("shapeshifting", "appearance change", "disguise", "faceless"),
                5 to listOf("spirit body threads", "marionette control"),
                4 to listOf("worms of spirit", "maggot swarm", "splitting worms", "marionette swap"),
                3 to listOf("historical void", "historical projection", "summon from history"),
                2 to listOf("granting wishes", "miracle", "resurrection", "utopia"),
                1 to listOf("grafting", "reassembly", "realm of mysteries", "concealed kingdom"),
                0 to listOf("fooling", "blind stupidity", "fooling time", "fooling history", "fooling fate"),
            ),
            traits = listOf("spirit body threads", "paper figurine", "flaming jump", "air bullet", "historical void", "grafting", "marionettist", "klein moretti", "zaratul", "antigonus"),
        ),
        PathwaySpec(
            name = "Error",
            aliases = listOf("Marauder", "Marauder Pathway", "Error Pathway", "Swindler"),
            sefirot = "Sefirah Castle",
            ats = "Lord of the Mysteries",
            seqs = mapOf(9 to "Marauder", 8 to "Swindler", 7 to "Cryptologist", 6 to "Prometheus", 5 to "Dream Stealer", 4 to "Parasite", 3 to "Mentor of Deceit", 2 to "Trojan Horse of Destiny", 1 to "Worm of Time", 0 to "Error"),
            abilities = mapOf(
                9 to listOf("sleight of hand", "pickpocket", "theft", "stealing"),
                8 to listOf("deception", "persuasion", "con", "swindling"),
                7 to listOf("decryption", "code breaking", "deciphering"),
                6 to listOf("stealing beyonder powers", "theft of flame", "stealing thoughts"),
                5 to listOf("stealing dreams", "dream manipulation", "stealing actions"),
                4 to listOf("parasitism", "worms of time", "host control"),
                3 to listOf("deceiving fate", "deceit", "misdirection"),
                2 to listOf("stealing destiny", "usurping fate", "trojan horse"),
                1 to listOf("time manipulation", "loop of time", "stopping time", "aging", "clock"),
                0 to listOf("creating errors", "exploiting loopholes", "monocle"),
            ),
            traits = listOf("time manipulation", "parasite", "worms of time", "amon", "pallez zoroast", "monocle", "theft", "stealing destiny"),
        ),
        PathwaySpec(
            name = "Door",
            aliases = listOf("Apprentice", "Apprentice Pathway", "Door Pathway"),
            sefirot = "Sefirah Castle",
            ats = "Lord of the Mysteries",
            seqs = mapOf(9 to "Apprentice", 8 to "Trickmaster", 7 to "Astrologer", 6 to "Scribe", 5 to "Traveler", 4 to "Secrets Sorcerer", 3 to "Wanderer", 2 to "Planeswalker", 1 to "Key of Stars", 0 to "Door"),
            abilities = mapOf(
                9 to listOf("door opening", "passing through walls", "escaping barriers", "unlocking"),
                8 to listOf("flashbang", "freezing wind", "electric shock", "tumble", "fog", "flash"),
                7 to listOf("astrology", "astrolabe", "crystal ball", "divination"),
                6 to listOf("recording beyonder powers", "replicating abilities"),
                5 to listOf("teleportation", "spirit world travel", "blinking"),
                4 to listOf("space concealment", "exile", "spatial cage"),
                3 to listOf("wandering cosmos", "astral projection", "starlight"),
                2 to listOf("reproducing scenes", "conceptual travel", "spatial avatar"),
                1 to listOf("spatial positioning", "starlight", "sealed space"),
                0 to listOf("sealing", "opening any door", "infinite space"),
            ),
            traits = listOf("teleportation", "recording", "passing through walls", "fors wall", "bethel abraham", "mr door", "astrologer"),
        ),
        PathwaySpec(
            name = "Visionary",
            aliases = listOf("Spectator", "Spectator Pathway", "Visionary Pathway"),
            sefirot = "Chaos Sea",
            ats = "God Almighty",
            seqs = mapOf(9 to "Spectator", 8 to "Telepathist", 7 to "Psychiatrist", 6 to "Hypnotist", 5 to "Dreamwalker", 4 to "Manipulator", 3 to "Dream Weaver", 2 to "Discerner", 1 to "Author", 0 to "Visionary"),
            abilities = mapOf(
                9 to listOf("body language reading", "observation", "microexpressions", "calm detachment"),
                8 to listOf("mind reading", "reading surface thoughts", "telepathy"),
                7 to listOf("placate", "soothing frenzy", "psychological cue", "frenzy"),
                6 to listOf("hypnosis", "battle hypnosis", "memory manipulation"),
                5 to listOf("entering dreams", "guidance in dreams", "dragon scales", "mind storm"),
                4 to listOf("mind domain", "emotional manipulation", "incomplete mythical creature form"),
                3 to listOf("weaving dreams into reality", "virtual persona"),
                2 to listOf("reading sea of collective subconscious", "discernment"),
                1 to listOf("authoring fate", "reasonable development", "quill of alzuhod"),
                0 to listOf("envisioning", "imagining into reality", "mind world"),
            ),
            traits = listOf("mind reading", "hypnosis", "placate", "audrey hall", "susie", "adam", "ankewelt", "reasonable development"),
        ),
        PathwaySpec(
            name = "Tyrant",
            aliases = listOf("Sailor", "Sailor Pathway", "Tyrant Pathway", "Storm"),
            sefirot = "Chaos Sea",
            ats = "God Almighty",
            seqs = mapOf(9 to "Sailor", 8 to "Folk of Rage", 7 to "Seafarer", 6 to "Wind-blessed", 5 to "Ocean Songster", 4 to "Cataclysmic Interrer", 3 to "Sea King", 2 to "Calamity", 1 to "Thunder God", 0 to "Tyrant"),
            abilities = mapOf(
                9 to listOf("night vision", "swimming", "water breathing", "balance on ship", "superhuman strength"),
                8 to listOf("berserk strength", "rage burst"),
                7 to listOf("water magic", "navigating storms", "aquatic control"),
                6 to listOf("flight", "gliding", "wind blades", "gale"),
                5 to listOf("lightning strike", "sonic roar", "singing lightning"),
                4 to listOf("tsunami", "earthquake", "storm calamity"),
                3 to listOf("controlling sea creatures", "lightning storm", "ruling oceans"),
                2 to listOf("natural disasters", "hurricane", "electromagnetic calamity"),
                1 to listOf("divine thunder", "turning into lightning"),
                0 to listOf("tyranny", "total storm authority", "leodero"),
            ),
            traits = listOf("lightning", "flight", "water", "storm", "alger wilson", "leodero", "tyrant"),
        ),
        PathwaySpec(
            name = "Sun",
            aliases = listOf("Bard", "Bard Pathway", "Sun Pathway", "Eternal Blazing Sun"),
            sefirot = "Chaos Sea",
            ats = "God Almighty",
            seqs = mapOf(9 to "Bard", 8 to "Light Suppliant", 7 to "Solar High Priest", 6 to "Notary", 5 to "Priest of Light", 4 to "Unshadowed", 3 to "Justice Mentor", 2 to "Lightseeker", 1 to "White Angel", 0 to "Sun"),
            abilities = mapOf(
                9 to listOf("inspiring song", "courage hymn", "bard music", "buff allies"),
                8 to listOf("summoning light", "radiance", "holiness"),
                7 to listOf("sunlight", "purification", "holy light", "anti-undead"),
                6 to listOf("contract notarization", "boosting beyonder effects", "effective oath"),
                5 to listOf("light of purification", "cleansing corruption", "oath", "flaring sun"),
                4 to listOf("unshadowed spear", "unshadowed domain", "banishing darkness"),
                3 to listOf("order", "purging evil", "justice decree"),
                2 to listOf("blazing sun incarnate", "dispelling darkness"),
                1 to listOf("purest light", "angelic radiance"),
                0 to listOf("aucuses", "eternal light", "star authority"),
            ),
            traits = listOf("purification", "notary", "contract", "derrick berg", "aucuses", "unshadowed"),
        ),
        PathwaySpec(
            name = "White Tower",
            aliases = listOf("Reader", "Reader Pathway", "White Tower Pathway", "Knowledge"),
            sefirot = "Chaos Sea",
            ats = "God Almighty",
            seqs = mapOf(9 to "Reader", 8 to "Student of Ratiocination", 7 to "Detective", 6 to "Polymath", 5 to "Mysticism Magister", 4 to "Prophet", 3 to "Cognizer", 2 to "Wisdom Angel", 1 to "Omniscient Eye", 0 to "White Tower"),
            abilities = mapOf(
                9 to listOf("enhanced memory", "rapid reading", "learning rituals"),
                8 to listOf("deductive reasoning", "logic", "crime scene analysis"),
                7 to listOf("combat prediction", "weakness analysis", "forensics"),
                6 to listOf("analyzing and imitating beyonder powers", "broad knowledge"),
                5 to listOf("spell creation", "custom mysticism spells"),
                4 to listOf("danger prophecy", "foresight", "premonition"),
                3 to listOf("grasping essence of phenomena", "dispel"),
                2 to listOf("encyclopedic wisdom", "mirroring spells"),
                1 to listOf("seeing all secrets", "omniscient gaze"),
                0 to listOf("herabergen", "omniscience", "spell foundation"),
            ),
            traits = listOf("deduction", "edwina edwards", "herabergen", "polymath", "white tower", "lenberg"),
        ),
        PathwaySpec(
            name = "Hanged Man",
            aliases = listOf("Secrets Suppliant", "Secrets Suppliant Pathway", "Hanged Man Pathway"),
            sefirot = "Chaos Sea",
            ats = "God Almighty",
            seqs = mapOf(9 to "Secrets Suppliant", 8 to "Listener", 7 to "Shadow Ascetic", 6 to "Rose Bishop", 5 to "Shepherd", 4 to "Black Knight", 3 to "Trinity Templar", 2 to "Profane Presbyter", 1 to "Dark Angel", 0 to "Hanged Man"),
            abilities = mapOf(
                9 to listOf("ritual magic", "dealing with evil entities", "mystic knowledge"),
                8 to listOf("hearing hidden whispers", "listening to deities", "sound sensitivity"),
                7 to listOf("controlling shadows", "shadow concealment", "turning into shadow"),
                6 to listOf("flesh and blood magic", "blood regeneration", "reshaping organs"),
                5 to listOf("grazing souls", "absorbing beyonder characteristics and souls"),
                4 to listOf("degeneration", "shadow armor", "fallen corruption"),
                3 to listOf("flesh spirit shadow trinity", "curse"),
                2 to listOf("blasphemy", "degenerate authority"),
                1 to listOf("sasrir", "corruption", "degeneration dominion"),
                0 to listOf("true creator", "bearing sins", "sacrifice"),
            ),
            traits = listOf("grazing souls", "creeping hunger", "flesh and blood", "true creator", "aurora order", "lovia", "sasrir"),
        ),
        PathwaySpec(
            name = "Darkness",
            aliases = listOf("Sleepless", "Sleepless Pathway", "Darkness Pathway", "Evernight"),
            sefirot = "River of Eternal Darkness",
            ats = "Eternal Darkness",
            seqs = mapOf(9 to "Sleepless", 8 to "Midnight Poet", 7 to "Nightmare", 6 to "Soul Assurer", 5 to "Spirit Warlock", 4 to "Nightwatcher", 3 to "Horror Bishop", 2 to "Servant of Concealment", 1 to "Knight of Misfortune", 0 to "Darkness"),
            abilities = mapOf(
                9 to listOf("minimal sleep", "nocturnal strength boost", "dark vision"),
                8 to listOf("pacifying poems", "suppressing spirit", "sleep poetry"),
                7 to listOf("dream invasion", "pulling into dreams", "dream manipulation"),
                6 to listOf("calming rampant spirits", "requiem"),
                5 to listOf("commanding natural and resentful spirits", "spirit channeling"),
                4 to listOf("darkness domain", "horror", "nocturnal concealment"),
                3 to listOf("mental terror", "fear inducement"),
                2 to listOf("concealment", "arianna", "hiding secrets and spaces"),
                1 to listOf("misfortune", "calamity curse"),
                0 to listOf("amanises", "evernight", "concealment and tranquility"),
            ),
            traits = listOf("dream", "nightmare", "nighthawks", "dunn smith", "leonard mitchell", "evernight", "amanises", "concealment"),
        ),
        PathwaySpec(
            name = "Death",
            aliases = listOf("Corpse Collector", "Corpse Collector Pathway", "Death Pathway"),
            sefirot = "River of Eternal Darkness",
            ats = "Eternal Darkness",
            seqs = mapOf(9 to "Corpse Collector", 8 to "Gravedigger", 7 to "Spirit Medium", 6 to "Spirit Guide", 5 to "Gatekeeper", 4 to "Undying", 3 to "Ferryman", 2 to "Death Consul", 1 to "Pale Emperor", 0 to "Death"),
            abilities = mapOf(
                9 to listOf("corpse resistance", "talking with corpses", "resisting cold and decay"),
                8 to listOf("combatting undead", "spirit sight", "tomb knowledge"),
                7 to listOf("spirit channeling", "mediumship", "commanding zombies"),
                6 to listOf("guiding spirits", "undead army", "slumber"),
                5 to listOf("underworld gate", "internal underworld", "summoning underworld spirits"),
                4 to listOf("resurrection cycle", "death immunity", "amnesia every 60 years"),
                3 to listOf("river styx water", "ferry of death", "passing souls"),
                2 to listOf("enslaving the dead", "azik eggers", "pale authority"),
                1 to listOf("pale annihilation", "absolute death dominion"),
                0 to listOf("salinger", "end of all life", "underworld ruler"),
            ),
            traits = listOf("corpse", "undead", "underworld", "azik eggers", "salinger", "daly simone", "frye", "river styx"),
        ),
        PathwaySpec(
            name = "Twilight Giant",
            aliases = listOf("Warrior", "Warrior Pathway", "Twilight Giant Pathway", "Combat"),
            sefirot = "River of Eternal Darkness",
            ats = "Eternal Darkness",
            seqs = mapOf(9 to "Warrior", 8 to "Pugilist", 7 to "Weapon Master", 6 to "Dawn Paladin", 5 to "Guardian", 4 to "Demon Hunter", 3 to "Silver Knight", 2 to "Glory", 1 to "Hand of God", 0 to "Twilight Giant"),
            abilities = mapOf(
                9 to listOf("mastery of weapons", "superhuman physique", "combat instinct"),
                8 to listOf("close-quarters fist fighting", "agility", "weak-point strikes"),
                7 to listOf("expert with all weapons", "mystic armament proficiency"),
                6 to listOf("light of dawn", "hurricane of light", "dawn armor"),
                5 to listOf("shield of light", "absolute defense", "guardian"),
                4 to listOf("hunting demons", "eye of demon hunting", "mercury alchemy", "mind concealment"),
                3 to listOf("mercury blades", "light-speed slash", "silver rapier"),
                2 to listOf("blessing of glory", "resisting decline"),
                1 to listOf("twilight sword", "divine might"),
                0 to listOf("aurmir", "badheil", "twilight", "decay of time"),
            ),
            traits = listOf("light of dawn", "colin iliad", "badheil", "aurmir", "silver knight", "twilight"),
        ),
        PathwaySpec(
            name = "Red Priest",
            aliases = listOf("Hunter", "Hunter Pathway", "Red Priest Pathway"),
            sefirot = "City of Calamity",
            ats = "Calamity of Destruction",
            seqs = mapOf(9 to "Hunter", 8 to "Provoker", 7 to "Pyromaniac", 6 to "Conspirator", 5 to "Reaper", 4 to "Iron-blooded Knight", 3 to "War Bishop", 2 to "Weather Warlock", 1 to "Conqueror", 0 to "Red Priest"),
            abilities = mapOf(
                9 to listOf("enhanced tracking senses", "trap setting", "wilderness survival", "heightened senses"),
                8 to listOf("provoking", "taunting", "enraging enemies", "aggro"),
                7 to listOf("fire manipulation", "flames", "crimson fireballs", "fire raven"),
                6 to listOf("cunning conspiracies", "weakness exploitation", "misdirection"),
                5 to listOf("culling blow", "lethal weakness strike", "slaughter"),
                4 to listOf("steel army", "linking allies strength", "iron blooded"),
                3 to listOf("chain of command", "war rally", "weather fog"),
                2 to listOf("controlling weather", "crimson fire storm", "lightning and frost"),
                1 to listOf("conquest", "subduing armies", "medici"),
                0 to listOf("war", "destroying everything", "sauron einhorn medici"),
            ),
            traits = listOf("enhanced tracking senses", "trap", "fire", "provoker", "danitz", "anderson hood", "medici"),
        ),
        PathwaySpec(
            name = "Demoness",
            aliases = listOf("Assassin", "Assassin Pathway", "Demoness Pathway", "Witch"),
            sefirot = "City of Calamity",
            ats = "Calamity of Destruction",
            seqs = mapOf(9 to "Assassin", 8 to "Instigator", 7 to "Witch", 6 to "Demoness of Pleasure", 5 to "Demoness of Affliction", 4 to "Demoness of Despair", 3 to "Demoness of Unaging", 2 to "Demoness of Catastrophe", 1 to "Demoness of Apocalypse", 0 to "Demoness"),
            abilities = mapOf(
                9 to listOf("stealth", "shadow hiding", "backstab", "light steps", "eagle vision"),
                8 to listOf("inciting riots", "sowing discord", "instigating malice"),
                7 to listOf("gender change to female", "black flames", "frost magic", "mirror substitution"),
                6 to listOf("charm", "spider silk", "seduction", "illusion"),
                5 to listOf("plague", "diseases", "affliction curses"),
                4 to listOf("stone Petrification", "black mirror world", "despair plague"),
                3 to listOf("immortal youth", "mirror resurrection"),
                2 to listOf("large-scale catastrophes", "natural disasters"),
                1 to listOf("apocalypse", "world ruin"),
                0 to listOf("cheek", "primordial demoness", "catastrophe and chaos"),
            ),
            traits = listOf("witch", "trissy", "tracy", "cheek", "black flames", "mirror substitution", "instigator", "plague"),
        ),
        PathwaySpec(
            name = "Hermit",
            aliases = listOf("Mystery Pryer", "Mystery Pryer Pathway", "Hermit Pathway"),
            sefirot = "Knowledge Moor",
            ats = "Demon of Knowledge",
            seqs = mapOf(9 to "Mystery Pryer", 8 to "Melee Scholar", 7 to "Warlock", 6 to "Scrolls Professor", 5 to "Constellations Master", 4 to "Mysticologist", 3 to "Clairvoyant", 2 to "Sage", 1 to "Knowledge Emperor", 0 to "Hermit"),
            abilities = mapOf(
                9 to listOf("eyes of mystery prying", "ritual magic", "do as you please"),
                8 to listOf("spell-infused melee", "martial arts magic"),
                7 to listOf("various spells", "alchemy scrolls", "potions"),
                6 to listOf("scribing mystical scrolls", "scroll magic"),
                5 to listOf("starlight cage", "turning into starlight", "constellation magic"),
                4 to listOf("mystical re-enactment", "fairy tale magic", "folklore spells"),
                3 to listOf("distant clairvoyance", "information stream"),
                2 to listOf("pure information lifeform", "mystical knowledge"),
                1 to listOf("turning thoughts to information", "knowledge infusion"),
                0 to listOf("hidden sage", "mysticism knowledge"),
            ),
            traits = listOf("eyes of mystery prying", "cattleya", "bernadette gustav", "old neil", "hidden sage", "moses ascetic order"),
        ),
        PathwaySpec(
            name = "Paragon",
            aliases = listOf("Savant", "Savant Pathway", "Paragon Pathway", "Craftsmanship"),
            sefirot = "Knowledge Moor",
            ats = "Demon of Knowledge",
            seqs = mapOf(9 to "Savant", 8 to "Archaeologist", 7 to "Appraiser", 6 to "Artisan", 5 to "Astronomer", 4 to "Alchemist", 3 to "Arcane Scholar", 2 to "Knowledge Magister", 1 to "Illuminator", 0 to "Paragon"),
            abilities = mapOf(
                9 to listOf("memorizing machinery", "physics mastery", "precise blueprints"),
                8 to listOf("ancient relics identification", "combat mechanics"),
                7 to listOf("appraising sealed artifacts", "identifying characteristics"),
                6 to listOf("forging mystical items", "crafting beyonder artifacts"),
                5 to listOf("starlight cannon", "astronomy mechanics"),
                4 to listOf("life creation", "golems", "chemical synthesis"),
                3 to listOf("arcane technology", "dimensional engines"),
                2 to listOf("natural laws application", "scientific wonders"),
                1 to listOf("civilization advancement", "radiant enlightenment"),
                0 to listOf("stiano", "god of steam and machinery", "essence of technology"),
            ),
            traits = listOf("artisan", "roselle gustav", "steam", "machinery hivemind", "forging", "stiano", "savant"),
        ),
        PathwaySpec(
            name = "Wheel of Fortune",
            aliases = listOf("Monster", "Monster Pathway", "Wheel of Fortune Pathway", "Fate"),
            sefirot = "Key of Light",
            ats = "Key of Light",
            seqs = mapOf(9 to "Monster", 8 to "Robot", 7 to "Lucky One", 6 to "Calamity Priest", 5 to "Winner", 4 to "Misfortune Mage", 3 to "Chaoswalker", 2 to "Soothsayer", 1 to "Snake of Mercury", 0 to "Wheel of Fortune"),
            abilities = mapOf(
                9 to listOf("spiritual intuition", "seeing horrors beyond normal sight"),
                8 to listOf("extreme precision", "logical emotionlessness", "calculation"),
                7 to listOf("immense good luck", "passive fortune"),
                6 to listOf("attracting calamities", "disaster manipulation"),
                5 to listOf("accumulating luck", "unbeatable fortune"),
                4 to listOf("inflicting misfortune", "accidents"),
                3 to listOf("chaotic probability", "unpredictable destiny"),
                2 to listOf("prophecy", "divining fate"),
                1 to listOf("restarting fate cycle", "reboot", "reincarnation"),
                0 to listOf("probability", "fate itself", "will auceptin", "ouroboros"),
            ),
            traits = listOf("spiritual intuition", "luck", "snake of mercury", "will auceptin", "ouroboros", "life school of thought", "ice cream"),
        ),
        PathwaySpec(
            name = "Mother",
            aliases = listOf("Planter", "Planter Pathway", "Mother Pathway", "Earth Mother"),
            sefirot = "Brood Hive",
            ats = "Goddess of Origin",
            seqs = mapOf(9 to "Planter", 8 to "Doctor", 7 to "Harvest Priest", 6 to "Biologist", 5 to "Druid", 4 to "Classical Alchemist", 3 to "Pallbearer", 2 to "Desolate Matriarch", 1 to "Naturewalker", 0 to "Mother"),
            abilities = mapOf(
                9 to listOf("cultivating plants", "weather intuition", "soil sense"),
                8 to listOf("healing wounds", "medical mastery", "anatomy", "surgery"),
                7 to listOf("bumper crops", "rapid plant growth", "abundance"),
                6 to listOf("crossbreeding", "creating new species", "genetic mastery"),
                5 to listOf("summoning natural spirits", "bear/eagle transformation", "earth control"),
                4 to listOf("homunculus alchemy", "reforming flesh"),
                3 to listOf("decay and rebirth", "life cycle"),
                2 to listOf("barren desolation", "giving birth to life"),
                1 to listOf("merging with nature", "forest dominion"),
                0 to listOf("lilith", "earth mother", "reproduction and harvest"),
            ),
            traits = listOf("frank lee", "healing", "plants", "crossbreeding", "mushroom", "lilith", "earth mother", "doctor"),
        ),
        PathwaySpec(
            name = "Moon",
            aliases = listOf("Apothecary", "Apothecary Pathway", "Moon Pathway"),
            sefirot = "Brood Hive",
            ats = "Goddess of Origin",
            seqs = mapOf(9 to "Apothecary", 8 to "Beast Tamer", 7 to "Vampire", 6 to "Potions Professor", 5 to "Scarlet Scholar", 4 to "Shaman King", 3 to "High Summoner", 2 to "Life-Giver", 1 to "Beauty Goddess", 0 to "Moon"),
            abilities = mapOf(
                9 to listOf("brewing medicine", "herbalism", "treating ailments"),
                8 to listOf("taming animals", "communicating with beasts"),
                7 to listOf("sanguine bloodline", "wings of darkness", "abyss shackles", "moonlight spells"),
                6 to listOf("complex mystical potions", "beyonders potion mastery"),
                5 to listOf("full moon blessing", "crimson moonlight", "bat swarm"),
                4 to listOf("moon paper figurine", "spirit summoning", "blood transformation"),
                3 to listOf("summoning astral creatures", "moon gate"),
                2 to listOf("creating life", "vitality"),
                1 to listOf("supreme beauty", "lunar charm"),
                0 to listOf("crimson moon", "emlyn white", "lilith"),
            ),
            traits = listOf("emlyn white", "sanguine", "vampire", "apothecary", "potions", "beast tamer", "utravsky", "dolls"),
        ),
        PathwaySpec(
            name = "Abyss",
            aliases = listOf("Criminal", "Criminal Pathway", "Abyss Pathway"),
            sefirot = "Tenebrous World",
            ats = "Father of Devils",
            seqs = mapOf(9 to "Criminal", 8 to "Unwinged Angel", 7 to "Serial Killer", 6 to "Devil", 5 to "Desire Apostle", 4 to "Demon", 3 to "Blatherer", 2 to "Bloody Archduke", 1 to "Filthy Monarch", 0 to "Abyss"),
            abilities = mapOf(
                9 to listOf("weapon proficiency", "criminal instinct", "dark aura"),
                8 to listOf("cold-blooded physique", "poison resistance", "acid/frost skin"),
                7 to listOf("deadly malice", "stealth murder", "brutality"),
                6 to listOf("danger premonition", "sulfur fireball", "filthy language"),
                5 to listOf("igniting desires", "avatar of desire", "emotional corruption"),
                4 to listOf("demonic form", "curse", "malice"),
                3 to listOf("blathering", "mind destruction"),
                2 to listOf("hellfire", "abyssal domain"),
                1 to listOf("filth", "fallen authority"),
                0 to listOf("farbauti", "dark side of the universe", "devil"),
            ),
            traits = listOf("danger premonition", "devil", "malice", "farbauti", "criminal", "desire apostle", "serial killer"),
        ),
        PathwaySpec(
            name = "Chained",
            aliases = listOf("Prisoner", "Prisoner Pathway", "Chained Pathway", "Mutant"),
            sefirot = "Tenebrous World",
            ats = "Father of Devils",
            seqs = mapOf(9 to "Prisoner", 8 to "Lunatic", 7 to "Werewolf", 6 to "Zombie", 5 to "Wraith", 4 to "Puppet", 3 to "Disciple of Silence", 2 to "Ancient Bane", 1 to "Abomination", 0 to "Chained"),
            abilities = mapOf(
                9 to listOf("picking locks", "restraint", "strong resilience"),
                8 to listOf("insane bursts of power", "pain resistance"),
                7 to listOf("lycanthropy", "wolf transformation", "claws and frost"),
                6 to listOf("rotting corpse strength", "cold immunity", "commanding dead"),
                5 to listOf("shapeshifting into spirit", "mirror blinking", "shriek", "possession"),
                4 to listOf("curse puppet", "controlling targets via dolls"),
                3 to listOf("enforcing silence", "muting beyonder abilities"),
                2 to listOf("ancient curses", "bane domain"),
                1 to listOf("suah", "monstrous corruption"),
                0 to listOf("chained god", "tolzna", "temperance vs indulgence"),
            ),
            traits = listOf("sharron", "maric", "wraith", "werewolf", "zombie", "rose school of thought", "temperance", "chained"),
        ),
        PathwaySpec(
            name = "Black Emperor",
            aliases = listOf("Lawyer", "Lawyer Pathway", "Black Emperor Pathway"),
            sefirot = "Nation of Disorder",
            ats = "The Anarchy",
            seqs = mapOf(9 to "Lawyer", 8 to "Barbarian", 7 to "Briber", 6 to "Baron of Corruption", 5 to "Mentor of Disorder", 4 to "Earl of the Fallen", 3 to "Frenzied Mage", 2 to "Duke of Entropy", 1 to "Prince of Abolition", 0 to "Black Emperor"),
            abilities = mapOf(
                9 to listOf("finding loopholes in rules", "persuasive eloquence", "rhetoric"),
                8 to listOf("physical brute force", "breaking rules by force"),
                7 to listOf("bribery", "weaken enemies", "charm and connect"),
                6 to listOf("distortion", "twisting rules and trajectories"),
                5 to listOf("disorder", "disrupting battlefield order"),
                4 to listOf("exploit", "fallen dominance", "magnifying effects"),
                3 to listOf("rule-breaking magic", "spatial disorder"),
                2 to listOf("entropy", "corrupting physics"),
                1 to listOf("abolition", "stripping beyonder traits"),
                0 to listOf("9 mausoleums", "resurrection if mausoleums remain", "solomon", "roselle", "george iii"),
            ),
            traits = listOf("distortion", "briber", "loophole", "9 mausoleums", "george iii", "solomon", "roselle gustav", "black emperor"),
        ),
        PathwaySpec(
            name = "Justiciar",
            aliases = listOf("Arbiter", "Arbiter Pathway", "Justiciar Pathway"),
            sefirot = "Nation of Disorder",
            ats = "The Anarchy",
            seqs = mapOf(9 to "Arbiter", 8 to "Sheriff", 7 to "Interrogator", 6 to "Judge", 5 to "Disciplinary Paladin", 4 to "Imperative Mage", 3 to "Chaos Hunter", 2 to "Balancer", 1 to "Hand of Order", 0 to "Justiciar"),
            abilities = mapOf(
                9 to listOf("authoritative presence", "deterrence", "order instinct"),
                8 to listOf("tracking within jurisdiction", "law enforcement"),
                7 to listOf("psychic piercing", "truth interrogation", "whip of mind"),
                6 to listOf("jurisdiction area", "imposing prohibitions", "here it is forbidden"),
                5 to listOf("punishment", "retribution against rule breakers"),
                4 to listOf("exile", "imprisonment", "imperative order"),
                3 to listOf("hunting disorder", "suppression"),
                2 to listOf("balancing powers", "equality domain"),
                1 to listOf("establishing world rules", "law authority"),
                0 to listOf("trunsoest", "order and law", "xio derecha"),
            ),
            traits = listOf("xio derecha", "psychic piercing", "prohibition", "arbiter", "sheriff", "judge", "trunsoest"),
        ),
    )

    val BOOK1_QA: List<Pair<String, String>> = listOf(
        "What is the protagonist's real name before transmigration in Lord of the Mysteries?" to "Zhou Mingrui",
        "What is the name of the protagonist's identity in the world of Lord of the Mysteries?" to "Klein Moretti",
        "Which Beyonder pathway does Klein Moretti walk?" to "The Fool Pathway (Seer Pathway)",
        "What happened during Zhou Mingrui's transmigration ritual in Tingen?" to "A four-step counterclockwise luck enhancement ritual reciting the Celestial Worthy's honorific name",
        "What words did Zhou Mingrui chant during the luck enhancement ritual?" to "The Immortal Lord of Heaven and Earth for Blessings; The Sky Lord of Heaven and Earth for Blessings",
        "Which university did the original Klein Moretti graduate from?" to "Khoy University",
        "What academic subject did the original Klein Moretti study at Khoy University?" to "History",
        "What was the name of the ancient notebook that led to Klein Moretti's original death?" to "The Antigonus Family Notebook",
        "Who were Klein Moretti's two friends who died over the Antigonus Family Notebook?" to "Welch McGovern and Naya",
        "Who are Klein Moretti's siblings in Tingen City?" to "Benson Moretti and Melissa Moretti",
        "What is the name of Klein Moretti's sister?" to "Melissa Moretti",
        "What is the name of Klein Moretti's older brother?" to "Benson Moretti",
        "What cover company did the Tingen Nighthawks operate behind?" to "Blackthorn Security Company",
        "Which street was Blackthorn Security Company located on?" to "Zouteland Street",
        "Which official Beyonder team in Tingen City did Klein join?" to "Nighthawks",
        "Who was the Captain of the Tingen City Nighthawks?" to "Dunn Smith",
        "Which orthodox deity do the Nighthawks serve?" to "Evernight Goddess",
        "Why did Old Neil lose control and have to be put down in Tingen?" to "He tried using hidden ritual magic to resurrect his dead fiancee Celeste",
        "Who was the Hidden Sage's corrupted teacher to Old Neil in Mystery Pryer?" to "The Hidden Sage",
        "Which woman did Dunn Smith secretly love among the Tingen Nighthawks?" to "Daly Simone",
        "What grade Sealed Artifact was the Antigonus Puppet in Ray Bieber's possession?" to "Sealed Artifact 2-049",
        "Which Nighthawk had a parasitic Sequence 1 Worm of Time hidden inside him in Tingen?" to "Leonard Mitchell",
        "What is the name of the Sequence 1 Marauder angel parasitizing Leonard Mitchell?" to "Pallez Zoroast",
        "Who orchestrated the True Creator's descent plot in Tingen City using Megose?" to "Ince Zangwill",
        "Which Grade 0 Sealed Artifact did Ince Zangwill steal from Saint Samuel Cathedral?" to "0-08 (Quill of Alzuhod)",
        "What is the Sealed Artifact 0-08?" to "Quill of Alzuhod",
        "What special power does the Quill of Alzuhod (0-08) possess?" to "Everything written as a story with it manifests into reality if logically plausible",
        "What caused the True Creator's spawn inside Megose to fail to descend in Tingen?" to "Dunn Smith sacrificed his own heart with Saint Selena's Ashes while Klein pierced it",
        "How did Klein Moretti resurrect after dying in the Battle of Tingen?" to "The mysterious gray fog (Sefirah Castle) revived him as a miracle of transmigration",
        "What did Klein do as a Clown at Tingen's circus before leaving his family behind?" to "He silently handed a chrysanthemum flower to Melissa and Benson before departing",
        "What is Klein's identity as a detective in Backlund?" to "Sherlock Moriarty",
        "What was the address of Sherlock Moriarty's rented house in Backlund?" to "15 Minsk Street",
        "What was the name of the cat Sherlock Moriarty cared for in Backlund?" to "Brody",
        "Who was Sherlock Moriarty's lawyer neighbor and friend in Backlund?" to "Jurgen Cooper",
        "What calling card did Klein leave on Lanevus's corpse after killing him in Backlund?" to "Tarot cards",
        "Which organization did Sharron and Maric oppose after splitting from the Chained pathway's Indulgence faction?" to "Rose School of Thought",
        "What philosophy do Sharron and Maric follow as Mutant/Chained Beyonders?" to "Temperance (Tempered restraint against desire)",
        "What alias did Klein use when liberating kidnapped girls from Capim?" to "Hero Bandit Black Emperor",
        "Who was the immortal amnesiac history professor who gave Klein a copper whistle?" to "Azik Eggers",
        "Whose son was Azik Eggers in the Fourth Epoch?" to "Death (Salinger)",
        "What Beyonder identity does the baby boy Will Auceptin hold?" to "Snake of Mercury (Sequence 1 of the Wheel of Fortune pathway)",
        "What dessert does Will Auceptin love eating the most?" to "Ice cream",
        "What species and Church did Emlyn White belong to when he first joined the Tarot Club?" to "Sanguine (Vampire) trapped in the Harvest Church",
        "Who was the gentle giant priest of the Harvest Church watching over Emlyn White?" to "Father Utravsky",
        "What is the name of Audrey Hall's golden retriever who swallowed a Spectator potion?" to "Susie",
        "Which Royal Prince of Loen collaborated with Demoness Trissy and Ince Zangwill?" to "Prince Edessak Augustus",
        "Who caused the Great Smog of Backlund using Despair Plague and air pollution?" to "King George III's faction with the Demoness Sect and Ince Zangwill",
        "Which poor elderly man dreamed of eating smoked bacon right before dying in the Great Smog of Backlund?" to "Old Kohler",
        "What is Klein's identity as a crazy adventurer in the Sonia Sea?" to "Gehrman Sparrow",
        "What mystical gun did Gehrman Sparrow commonly wield?" to "Death Knell",
        "Which grazing leather glove artifact did Klein loot from Senor/Backlund and carry as Gehrman Sparrow?" to "Creeping Hunger",
        "What special ability does the Mystical Item Creeping Hunger have?" to "It grazes souls and uses the Beyonder powers of devoured targets, requiring regular human flesh/souls",
        "Who became Gehrman Sparrow's loyal Pirate/Assistant after their failed ambush at Bansy Harbor?" to "Blazing Danitz",
        "Who was Vice Admiral Iceberg, captain of the Golden Dream?" to "Edwina Edwards",
        "Which island city in the Rorsted Archipelago is called the City of Generosity?" to "Bayam",
        "Which dying Sea God did Klein pretend to succeed in Bayam to claim the Sea God Scepter?" to "Sea God Kalvetua",
        "Which magical sealed book trapped Giant Groselle, Elf Siatas, and Mobet Zoroast inside?" to "Groselle's Travels",
        "Which Sequence 0 dragon created Groselle's Travels?" to "Ankewelt (Dragon of Imagination)",
        "Who is Klein's terrifying messenger who carries four blonde red-eyed heads?" to "Reinette Tinekerr",
        "What price did Reinette Tinekerr demand for delivering each letter?" to "One gold coin per delivery",
        "Who was the Queen Mystic and daughter of Emperor Roselle Gustav?" to "Bernadette Gustav",
        "Who were the Four Kings of the Five Seas?" to "Nast Solomon, Reinette Tinekerr, Queen Mystic Bernadette, and King of Immortality Agalito",
        "Who is known as the Mushroom King for bizarre crossbreeding experiments on the Future?" to "Frank Lee",
        "What did Klein need to hear in the Sonia Sea to complete the Sequence 5 Marionettist ritual?" to "A mermaid's singing",
        "Who was the famously unlucky treasure-hunter Hunter who survived alongside Gehrman Sparrow?" to "Anderson Hood",
        "What is Klein's identity as a wealthy tycoon in Backlund?" to "Dwayne Dantes",
        "Which street was Dwayne Dantes's mansion located on in Backlund?" to "160 Boklund Street",
        "Who was Dwayne Dantes's loyal valet in Backlund?" to "Richardson",
        "Which church in Backlund held Saint Samuel Cathedral and its Chanis Gate?" to "Church of the Evernight Goddess",
        "Where did Ince Zangwill die to Klein Moretti, Leonard Mitchell, and Daly Simone?" to "East Balam (Southern Continent)",
        "How did Daly Simone die right after helping kill Ince Zangwill?" to "Lost control after over-exhausting her Spirit Medium powers, sharing one last dance with Dunn's spirit",
        "Who arrived at Ince Zangwill's battlefield immediately after his death to reclaim 0-08?" to "Adam",
        "What main Sequence 4 Beyonder characteristic did Klein use to advance to Bizarro Sorcerer?" to "The Bizarro Sorcerer characteristic purified from Panatiya / Hornacis / Ince's battle",
        "What distinguishing accessory does Amon famously wear?" to "A crystal monocle over his right eye",
        "Which eye does Amon wear his crystal monocle on?" to "Right eye",
        "Who are the two sons of the Ancient Sun God who became Kings of Angels?" to "Adam and Amon",
        "Why did King George III construct nine secret mausoleums across the Loen Kingdom?" to "To perform the Black Emperor Sequence 0 Apotheosis Ritual",
        "How did Klein Moretti ruin King George III's Black Emperor apotheosis?" to "Destroyed the secret mausoleums during the ceremony with the Tarot Club and allies",
        "What happens if a Black Emperor is killed while at least one of their nine mausoleums survives?" to "They can revive from the surviving order and mausoleums",
        "Which Sequence 3 ritual did Klein complete by breaking free of historical stagnation with Zaratul/Amon nearby?" to "Scholar of Yore (separating from reality for at least 300 years of history)",
        "Where did Amon kidnap Klein right after George III's death to trap him and hunt Sefirah Castle?" to "Chernobyl in the Forsaken Land of the Gods",
        "What secret about Earth's past was revealed when Klein saw the ruins of Chernobyl?" to "The First Epoch was modern Earth, and the Forsaken Land is the shattered former Eastern Continent",
        "What hung inside the gray fog above Sefirah Castle alongside Zhou Mingrui?" to "Transparent light cocoons holding people from the modern pre-cataclysm era (including Roselle and Amanises)",
        "Which City of Silver Chief sacrificed himself to open the Giant King's Court doors to sunlight?" to "Colin Iliad",
        "What were Chief Colin Iliad's dying words upon finally seeing sunlight outside the Forsaken Land?" to "Light was the meaning to everything",
        "Who betrayed and feasted upon the Ancient Sun God at the end of the Third Epoch?" to "Leodero (Lord of Storms), Aucuses (Eternal Sun), and Herabergen (God of Wisdom)",
        "Which secret organization did Sasrir, Ouroboros, Medici, Evernight, and Amon form to orchestrate the Ancient Sun God's rebirth?" to "Rose Redemption",
        "Which Sequence 0 Goddess secretly usurped the Omebella identity of Giant King Aurmir's daughter?" to "Earth Mother Lilith",
        "What is the name of the isolated city in the Forsaken Land of the Gods where Derrick Berg lived?" to "City of Silver",
        "What is Klein's identity as a wandering miracle magician?" to "Merlin Hermes",
        "What is the name of the Grade 0 Wishing Lamp wielded by Merlin Hermes?" to "0-05 (Magic Wishing Lamp)",
        "Which Great Old One is sealed inside the Magic Wishing Lamp (0-05)?" to "The Genie / Son of Chaos (Indefinable Mist)",
        "What was the name of the marionette town Klein built in the Backlund outskirts for his Miracle Invoker ritual?" to "Utopia",
        "Who wrote the Roselle Diary that only Klein can read?" to "Emperor Roselle Gustav (Huang Tao)",
        "Why could only Klein read Emperor Roselle's secret diary?" to "It was written in Simplified Chinese",
        "Where was Emperor Roselle Gustav sealed after being corrupted on the Crimson Moon?" to "Inside his Black Emperor Mausoleum on Primordial Island",
        "Which Outer Deity corrupted Emperor Roselle when he explored the Crimson Moon?" to "Mother Goddess of Depravity",
        "What famous warning did Roselle write in his diary regarding the moon?" to "Beware of the Moon",
        "Which ancient Sequence 1 Attendant of Mysteries did Klein slay in Foggy Town to claim his characteristic?" to "Zaratul",
        "Who fused with the True Creator in Volume 8 to reclaim the Chaos Sea?" to "Adam",
        "What was the core requirement of The Fool's Sequence 0 Apotheosis Ritual?" to "Fooling time, history, or fate once (changing the perception of history across the world)",
        "Who sacrificed himself to free the Abraham Family from the Full Moon curse before Amon stole his Sequence 0?" to "Mr. Door (Bethel Abraham)",
        "Which two Sequence 0 pathways did Amon simultaneously hold during the final battle in Sefirah Castle?" to "Error and Door",
        "How did Klein Moretti defeat Dual-Pathway True God Amon in the final battle?" to "Willingly awoke the Celestial Worthy's will more deeply than Amon dared and Grafted a Supernova onto Amon",
        "Why did Klein enter deep slumber in Sefirah Castle at the end of Book 1?" to "To resist and suppress the awakening will of the Celestial Worthy of Heaven and Earth",
        "Which final gesture concluded Book 1 of Lord of the Mysteries after Klein's slumber?" to "A tentacle protruding from a door playfully gave a high-five to Melissa's niece",
        "What is the name of the secret organization founded by Klein Moretti?" to "The Tarot Club",
        "What is the palace above the gray fog called?" to "Sefirah Castle",
        "What honorific name points to The Fool?" to "The Fool that doesn't belong to this era; The Mysterious Ruler above the Gray Fog; The King of Yellow and Black who wields good luck",
        "What is Audrey Hall's codename in the Tarot Club?" to "Justice",
        "What is Alger Wilson's codename in the Tarot Club?" to "The Hanged Man",
        "What is Derrick Berg's codename in the Tarot Club?" to "The Sun",
        "What is Fors Wall's codename in the Tarot Club?" to "The Magician",
        "What is Emlyn White's codename in the Tarot Club?" to "The Moon",
        "What is Cattleya's codename in the Tarot Club?" to "The Hermit",
        "What is Leonard Mitchell's codename in the Tarot Club?" to "The Star",
        "What is Xio Derecha's codename in the Tarot Club?" to "Judgement",
        "Which Tarot Club member walks the Spectator (Visionary) pathway?" to "Audrey Hall (Miss Justice)",
        "Which Tarot Club member walks the Sailor (Tyrant) pathway?" to "Alger Wilson (The Hanged Man)",
        "Which Tarot Club member walks the Bard (Sun) pathway?" to "Derrick Berg (The Sun)",
        "Which Tarot Club member walks the Apprentice (Door) pathway?" to "Fors Wall (The Magician)",
        "Which Tarot Club member walks the Moon (Apothecary) pathway?" to "Emlyn White (The Moon)",
        "Which Tarot Club member walks the Mystery Pryer (Hermit) pathway?" to "Cattleya (The Hermit)",
        "Which Tarot Club member walks the Sleepless (Darkness) pathway?" to "Leonard Mitchell (The Star)",
        "Which Tarot Club member walks the Arbiter (Justiciar) pathway?" to "Xio Derecha (Judgement)",
        "What is the golden rule for digesting Beyonder potions without losing control?" to "The Acting Method",
        "What are the two fundamental Beyonder laws governing potions and madness?" to "The Law of Beyonder Characteristics Conservation and the Law of Beyonder Characteristics Indestructibility",
        "How many standard Beyonder pathways exist on Earth in Lord of the Mysteries?" to "22 pathways",
        "Which two Great Old Ones are the Three Pillars of the Universe alongside Mother Goddess of Depravity?" to "Lord of the Mysteries and God Almighty",
        "Which Sefirah corresponds to the Fool, Error, and Door pathways?" to "Sefirah Castle",
        "Which Sefirah corresponds to the Visionary, Tyrant, Sun, White Tower, and Hanged Man pathways?" to "Chaos Sea",
        "Which Sefirah corresponds to Darkness, Death, and Twilight Giant pathways?" to "River of Eternal Darkness",
        "Which Sefirah corresponds to Red Priest and Demoness pathways?" to "City of Calamity",
        "Which Sefirah corresponds to Hermit and Paragon pathways?" to "Knowledge Moor",
        "Which Sefirah corresponds to the Wheel of Fortune (Monster) pathway?" to "Key of Light",
        "Which Sefirah corresponds to the Mother and Moon pathways?" to "Brood Hive",
        "Which Sefirah corresponds to the Abyss and Chained pathways?" to "Tenebrous World",
        "Which Sefirah corresponds to the Black Emperor and Justiciar pathways?" to "Nation of Disorder",
        "What is the currency system used in the Loen Kingdom?" to "Gold Pounds, Soli, and Pence",
        "How many Soli make one Gold Pound in the Loen Kingdom?" to "20 Soli",
        "How many Pence make one Soli in the Loen Kingdom?" to "12 Pence",
        "What is the name of the official Beyonder organization of the Church of the Lord of Storms?" to "Mandated Punishers",
        "What is the name of the official Beyonder organization of the Church of the God of Steam and Machinery?" to "Machinery Hivemind",
        "What is the name of the official Beyonder organization of the Church of the Eternal Blazing Sun?" to "The Inquisition",
        "What secret organization worships the True Creator?" to "Aurora Order",
        "What secret organization was originally founded by Ancient Sun God Adam as a spectator conspiracy?" to "Twilight Hermit Order",
        "What secret organization guards ancient Fool / Seer pathway secrets and Zaratul's lineage?" to "Secret Order",
        "Which Sealed Artifact is a white bone mask that traps or reflects gaze/spiritual influence?" to "0-02 (Trunsoest Brass Book) / 3-0782 (Mutant Emblem)",
        "What is Sealed Artifact 0-02?" to "The Trunsoest Brass Book",
        "What happens in the five Epochs of LOTM history?" to "First Epoch Modern Collapse, Second Epoch Ancient Gods, Third Epoch Cataclysm & ASG, Fourth Epoch Four Emperors War, Fifth Epoch Iron & Steam",
    )

    fun normText(s: String?): String =
        NON_ALNUM_RE.replace((s ?: "").lowercase(), " ").trim().replace(Regex("\\s+"), " ")

    fun toks(s: String?): Set<String> {
        val n = normText(s)
        return if (n.isEmpty()) emptySet() else n.split(' ').toSet()
    }

    fun stemToks(s: String?): Set<String> {
        val out = LinkedHashSet<String>()
        val low = (s ?: "").lowercase()
        for (m in HYPHEN_CODE_RE.findAll(low)) {
            out.add(m.value)
            out.add(m.value.replace("-", ""))
        }
        val cleaned = HYPHEN_CODE_RE.replace(low, " ")
        for (t in normText(cleaned).split(' ')) {
            if (t.isEmpty() || t == "0") continue
            out.add(t)
            IRREG_STEMS[t]?.let { out.add(it) }
            if (t.length > 4 && t.endsWith("es")) {
                out.add(t.dropLast(2))
                out.add(t.dropLast(1))
            } else if (t.length > 3 && t.endsWith("s")) {
                out.add(t.dropLast(1))
            }
            if (t.length > 5 && t.endsWith("ed")) {
                out.add(t.dropLast(2))
                out.add(t.dropLast(1))
            }
            if (t.length > 5 && t.endsWith("ing")) {
                val base = t.dropLast(3)
                out.add(base)
                out.add(base + "e")
            }
        }
        return out
    }

    fun isNegatedQuestion(q: String?): Boolean {
        val cleaned = NOT_ONLY_RE.replace(q ?: "", " ")
        return NEGATE_RE.containsMatchIn(cleaned)
    }

    private fun seqMatcherRatio(a: String, b: String): Double {
        if (a == b) return 1.0
        if (a.isEmpty() || b.isEmpty()) return 0.0
        val lenA = a.length
        val lenB = b.length
        var matches = 0
        fun matchBlocks(a0: Int, a1: Int, b0: Int, b1: Int) {
            var bestI = 0
            var bestJ = 0
            var bestSize = 0
            val dp = IntArray(b1 - b0 + 1)
            for (i in a0 until a1) {
                var prev = 0
                for (j in b0 until b1) {
                    val idx = j - b0 + 1
                    val tmp = dp[idx]
                    if (a[i] == b[j]) {
                        dp[idx] = prev + 1
                        if (dp[idx] > bestSize) {
                            bestSize = dp[idx]
                            bestI = i - bestSize + 1
                            bestJ = j - bestSize + 1
                        }
                    } else {
                        dp[idx] = 0
                    }
                    prev = tmp
                }
            }
            if (bestSize > 0) {
                matches += bestSize
                if (bestI > a0 && bestJ > b0) matchBlocks(a0, bestI, b0, bestJ)
                if (bestI + bestSize < a1 && bestJ + bestSize < b1) matchBlocks(bestI + bestSize, a1, bestJ + bestSize, b1)
            }
        }
        matchBlocks(0, lenA, 0, lenB)
        return (2.0 * matches) / (lenA + lenB)
    }

    fun matchStr(a: String?, b: String?): Float {
        val na = normText(a)
        val nb = normText(b)
        if (na.isEmpty() || nb.isEmpty()) return 0f
        if (na == nb) return 1f
        if (na in nb || nb in na) {
            val shorter = min(na.length, nb.length)
            val longer = max(na.length, nb.length)
            if (shorter >= 4 && shorter.toFloat() / max(1, longer) >= 0.45f) return 0.90f
        }
        val ta = na.split(' ').toSet()
        val tb = nb.split(' ').toSet()
        val inter = ta.count { it in tb }
        val f1 = (2.0 * inter) / max(1, ta.size + tb.size)
        val seq = seqMatcherRatio(na, nb)
        return (0.55 * f1 + 0.45 * seq).toFloat()
    }

    private data class PotionProfile(val norm: String, val seq: Int, val pathway: String)
    private data class BookDoc(
        val qRef: String,
        val aRef: String,
        val qrToks: Set<String>,
        val arToks: Set<String>,
        val factToks: Set<String>,
        val qrIdfSq: Double,
    )

    private val potionProfiles: List<PotionProfile> by lazy {
        PATHWAYS.flatMap { pw ->
            pw.seqs.map { (seq, pot) -> PotionProfile(normText(pot), seq, pw.name) }
        }
    }

    private val book1Data: Triple<Map<String, Double>, Double, List<BookDoc>> by lazy {
        val df = HashMap<String, Int>()
        val rawDocs = ArrayList<Triple<String, String, Triple<Set<String>, Set<String>, Set<String>>>>(BOOK1_QA.size)
        for ((qRef, aRef) in BOOK1_QA) {
            val qr = stemToks(qRef) - LORE_STOPWORDS
            val ar = stemToks(aRef) - LORE_STOPWORDS
            val ft = qr + ar
            rawDocs.add(Triple(qRef, aRef, Triple(qr, ar, ft)))
            for (t in ft) df[t] = (df[t] ?: 0) + 1
        }
        val nDocs = rawDocs.size
        val idfMap = HashMap<String, Double>(df.size)
        for ((t, cnt) in df) {
            idfMap[t] = ln((nDocs + 1.0) / (cnt + 1.0)) + 1.0
        }
        val idfDef = ln((nDocs + 1.0) / 1.0) + 1.0
        val indexed = rawDocs.map { (qRef, aRef, sets) ->
            val qrSq = max(1e-9, sets.first.sumOf { t -> val w = idfMap[t] ?: idfDef; w * w })
            BookDoc(qRef, aRef, sets.first, sets.second, sets.third, qrSq)
        }
        Triple(idfMap, idfDef, indexed)
    }

    private fun detectQuestionTarget(qn: String): Pair<Int?, List<PathwaySpec>> {
        var qSeq = SEQ_NUM_RE.find(qn)?.groupValues?.getOrNull(1)?.toIntOrNull()
        val matched = ArrayList<PathwaySpec>()
        for (pw in PATHWAYS) {
            var hit = (listOf(pw.name) + pw.aliases).any { al ->
                val aln = normText(al)
                aln.length >= 3 && aln in qn
            }
            if (!hit) {
                for ((sNum, pot) in pw.seqs) {
                    val pn = normText(pot)
                    if (pn.length >= 5 && Regex("\\b${Regex.escape(pn)}\\b").containsMatchIn(qn)) {
                        hit = true
                        if (qSeq == null) qSeq = sNum
                        break
                    }
                }
            }
            if (hit) matched.add(pw)
        }
        return qSeq to matched
    }

    fun detectPathwayNames(qn: String): Set<String> =
        detectQuestionTarget(qn).second.mapTo(HashSet()) { it.name }

    fun scoreCanonOptions(question: String, options: List<String>): List<Pair<Float, String>> {
        val qn = normText(question)
        val qToks = if (qn.isEmpty()) emptySet() else qn.split(' ').toSet()
        val (qSeq, matchedPws) = detectQuestionTarget(qn)
        val optNorms = options.map { normText(it) }
        val scores = DoubleArray(options.size)
        val reasons = Array(options.size) { "canon_none" }

        fun bump(idx: Int, v: Double, why: String) {
            scores[idx] += v
            if (reasons[idx] == "canon_none" || abs(v) >= 0.4) reasons[idx] = why
        }

        val askingPathway = "pathway" in qToks
        val askingSefirot = listOf("sefirah", "sefirot", "palace", "fog").any { it in qn }
        val askingAbility = listOf("ability", "power", "powers", "skill", "trait", "associated", "perform", "grant", "advancing").any { it in qn }
        val askingPotion = listOf("potion", "sequence", "called", "name").any { it in qn } && !askingPathway && !askingAbility

        if (matchedPws.isNotEmpty()) {
            val matchedNames = matchedPws.map { it.name }.toSet()
            for ((i, on) in optNorms.withIndex()) {
                if (on.isEmpty()) continue
                val otoks = on.split(' ').toSet()
                var bestPos = 0.0
                var bestWhy = ""
                for (pw in matchedPws) {
                    if (askingSefirot) {
                        val sSim = matchStr(on, pw.sefirot).toDouble()
                        if (sSim >= 0.65 && sSim * 1.4 > bestPos) {
                            bestPos = sSim * 1.4
                            bestWhy = "canon_sefirot:${pw.sefirot}"
                        }
                    }
                    if (askingPathway) {
                        for (al in listOf(pw.name) + pw.aliases) {
                            val pSim = matchStr(on, al).toDouble()
                            if (pSim >= 0.55 && pSim * 1.35 > bestPos) {
                                bestPos = pSim * 1.35
                                bestWhy = "canon_pathway:${pw.name}"
                            }
                        }
                    }
                    if (qSeq != null && qSeq in pw.seqs) {
                        val pot = pw.seqs[qSeq]!!
                        val potSim = matchStr(on, pot).toDouble()
                        if (potSim >= 0.65 && !askingAbility && potSim * 1.45 > bestPos) {
                            bestPos = potSim * 1.45
                            bestWhy = "canon_seq$qSeq:$pot"
                        }
                        for (ab in pw.abilities[qSeq].orEmpty()) {
                            val abSim = matchStr(on, ab).toDouble()
                            val abToks = toks(ab)
                            val ov = otoks.count { it in abToks }.toDouble() / max(1, abToks.size)
                            val scAb = max(abSim, if (ov >= 0.5) ov * 0.92 else 0.0)
                            val scBoost = 1.30 * scAb + (if (askingAbility) 0.25 else 0.0)
                            if (scAb >= 0.50 && scBoost > bestPos) {
                                bestPos = scBoost
                                bestWhy = "canon_ability:seq${qSeq}_${pw.name}"
                            }
                        }
                    } else {
                        for ((_, abList) in pw.abilities) {
                            for (ab in abList) {
                                val abToks = toks(ab)
                                val ov = otoks.count { it in abToks }.toDouble() / max(1, abToks.size)
                                val scAb = max(matchStr(on, ab).toDouble(), if (ov >= 0.5) ov * 0.85 else 0.0)
                                if (scAb >= 0.55 && 0.95 * scAb > bestPos) {
                                    bestPos = 0.95 * scAb
                                    bestWhy = "canon_pw_ability:${pw.name}"
                                }
                            }
                        }
                    }
                    for (tr in pw.traits) {
                        val trn = normText(tr)
                        if ((trn in on || matchStr(on, tr) >= 0.72f) && 0.75 > bestPos) {
                            bestPos = 0.75
                            if (bestWhy.isEmpty()) bestWhy = "canon_trait:${pw.name}"
                        }
                    }
                }
                if (bestPos > 0.0) bump(i, bestPos, bestWhy)

                for (pw2 in PATHWAYS) {
                    for ((s2, abList2) in pw2.abilities) {
                        for (ab2 in abList2) {
                            val ab2n = normText(ab2)
                            if (ab2n.length >= 6 && (ab2n == on || matchStr(on, ab2n) >= 0.78f)) {
                                val same = (pw2.name in matchedNames) && (qSeq == null || s2 == qSeq)
                                if (!same) bump(i, -0.45, "distractor:${pw2.name}_seq$s2")
                            }
                        }
                    }
                }
                if (askingPotion && qSeq != null) {
                    for (pp in potionProfiles) {
                        if (on == pp.norm && (pp.pathway !in matchedNames || pp.seq != qSeq)) {
                            bump(i, -0.50, "wrong_potion:${pp.pathway}_s${pp.seq}")
                        }
                    }
                }
            }
        }

        val (idfMap, idfDef, docs) = book1Data
        fun idf(tok: String): Double = idfMap[tok] ?: idfDef
        fun idfSum(toks: Set<String>): Double = toks.sumOf { idf(it) }
        fun idfSq(toks: Set<String>): Double = toks.sumOf { val w = idf(it); w * w }

        val qKey = stemToks(question) - LORE_STOPWORDS
        val qIdfSq = max(1e-9, idfSq(qKey))
        val qIdfTot = max(1e-9, idfSum(qKey))
        val optKeys = options.map { stemToks(it) - LORE_STOPWORDS }
        val optIdfTots = optKeys.map { max(1e-9, idfSum(it)) }
        val optEvidences = Array(options.size) { HashMap<Int, Pair<Double, String>>() }

        for ((rIdx, doc) in docs.withIndex()) {
            val sharedQ = qKey.intersect(doc.qrToks)
            val qSimTxt = matchStr(qn, doc.qRef).toDouble()
            val qIdfCos = if (sharedQ.isNotEmpty()) {
                sharedQ.sumOf { t -> val w = idf(t); w * w } / sqrt(qIdfSq * doc.qrIdfSq)
            } else 0.0
            val qIdfSim = if (sharedQ.size >= 2 || qSimTxt >= 0.52) max(qIdfCos, qSimTxt * 0.85) else 0.0

            if (qIdfSim >= 0.25) {
                val aNorm = normText(doc.aRef)
                val arIdfTot = max(1e-9, idfSum(doc.arToks))
                for ((i, on) in optNorms.withIndex()) {
                    if (on.isEmpty()) continue
                    val ok = optKeys[i]
                    val interOa = ok.intersect(doc.arToks)
                    var tokSc = 0.0
                    if (interOa.size >= 2) {
                        val iw = idfSum(interOa)
                        val rec = iw / optIdfTots[i]
                        val f1 = (2.0 * iw) / (optIdfTots[i] + arIdfTot)
                        tokSc = 0.65 * rec + 0.35 * f1
                    }
                    val aMatch = max(matchStr(on, aNorm).toDouble(), tokSc)
                    if (aMatch >= 0.48) {
                        val v = qIdfSim * aMatch * 1.45
                        val prev = optEvidences[i][rIdx]
                        if (prev == null || v > prev.first) {
                            optEvidences[i][rIdx] = v to "novel_lore:${doc.aRef.take(24)}"
                        }
                    }
                }
            }

            val sharedFact = qKey.intersect(doc.factToks)
            if (sharedFact.size >= 2) {
                val qFactRec = idfSum(sharedFact) / qIdfTot
                for ((i, on) in optNorms.withIndex()) {
                    val ok = optKeys[i]
                    if (on.isEmpty() || ok.isEmpty()) continue
                    val interOf = ok.intersect(doc.factToks)
                    if (interOf.isEmpty() || (interOf - qKey).isEmpty()) continue
                    val optInFact = idfSum(interOf) / optIdfTots[i]
                    if (optInFact >= 0.70) {
                        val valRev = qFactRec * optInFact * 1.15
                        val prev = optEvidences[i][rIdx]
                        if (prev == null || valRev > prev.first) {
                            optEvidences[i][rIdx] = valRev to "novel_rev:${options[i].take(24)}"
                        }
                    }
                }
            }
        }

        for (i in options.indices) {
            if (optEvidences[i].isEmpty()) continue
            val ranked = optEvidences[i].values.sortedByDescending { it.first }
            val evScore = ranked[0].first + (if (ranked.size >= 2) 0.35 * ranked[1].first else 0.0)
            if (evScore > scores[i]) {
                scores[i] = evScore
                reasons[i] = ranked[0].second
            }
        }

        return options.indices.map { i -> scores[i].toFloat() to reasons[i] }
    }
}
