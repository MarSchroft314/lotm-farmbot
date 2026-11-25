package com.lotm.farmbot.quiz

data class OcrWord(
    val x0: Float,
    val y0: Float,
    val x1: Float,
    val y1: Float,
    val text: String,
)

data class OcrLine(
    val x0: Float,
    val y0: Float,
    val x1: Float,
    val y1: Float,
    val text: String,
)

data class OcrScan(
    val w: Int,
    val h: Int,
    val lines: List<OcrLine>,
    val words: List<OcrWord>,
)

data class QuizState(
    val question: String = "",
    val options: List<String> = listOf("", "", "", ""),
    val cys: List<Float> = emptyList(),
    val greenIdx: Int? = null,
    val redIdx: Int? = null,
    val revealAnswer: String = "",
    val bottomBtn: Pair<Float, Float>? = null,
    val bottomText: String = "",
    val isRevealed: Boolean = false,
    val chapter: String = "",
    val revealExplanation: String = "",
)

data class QuizEntry(
    var q: String,
    var a: String,
    var verified: Boolean = false,
    val wrongAnswers: MutableList<String> = mutableListOf(),
    var explanation: String = "",
    var chapter: String = "",
    var mistakes: Int = 0,
)

data class QuizMistake(
    val q: String,
    var chapter: String = "",
    var correctAnswer: String = "",
    val wrongAnswers: MutableList<String> = mutableListOf(),
    var options: List<String> = emptyList(),
    var explanation: String = "",
    var by: String = "bot",
    var failCount: Int = 1,
    var mastered: Boolean = false,
    var lastFailedAt: String = "",
    var masteredAt: String = "",
)

data class OnlineResult(
    val bestIdx: Int,
    val confidence: Float,
    val scores: List<Float>,
    val source: String,
    val pageTitle: String = "",
    val snippet: String = "",
    val negated: Boolean = false,
)

data class PickDecision(
    val bestIdx: Int,
    val confidence: Float,
    val source: String,
    val clarify: String = "",
)
