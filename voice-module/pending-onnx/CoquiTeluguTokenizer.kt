package com.voice

import android.content.res.AssetManager

/**
 * Coqui's Telugu tokenizer, in Kotlin.
 *
 * It is small and it is the part that breaks a voice quietly: a wrong id does
 * not throw, it produces a sentence that sounds drunk. So it does the same two
 * things Coqui's `VitsCharacters` does, in the same order:
 *
 *  1. longest-match over the vocabulary, so a multi-character cluster is one
 *     token rather than two;
 *  2. intersperse the blank token between every token and at the start, which
 *     is what `add_blank` means in the model's own config.
 *
 * Characters the vocabulary does not contain are dropped, exactly as Coqui
 * drops them, and reported so the app can say so instead of swallowing it. The
 * shipped Telugu vocabulary is Telugu script only: Latin letters and digits are
 * dropped, which is why this voice cannot pronounce "YouTube".
 */
class CoquiTeluguTokenizer private constructor(
    private val vocab: Map<String, Int>,
    private val blankId: Int,
    private val maxTokenLength: Int,
) {
    data class Result(val ids: IntArray, val dropped: List<Char>)

    /**
     * Coqui's `multilingual_cleaners`, in the same order: lower case, replace
     * symbols, remove auxiliary symbols, collapse whitespace. The model was
     * trained on text that went through exactly this, so skipping it shifts
     * every id.
     */
    fun clean(text: String): String {
        var t = text.lowercase()
        t = t.replace(";", ",").replace(":", ",").replace("-", " ")
        t = t.replace("&", " and ")
        t = Regex("""[<>()\[\]"]+""").replace(t, "")
        t = Regex("""\s+""").replace(t, " ")
        return t.trim()
    }

    /** Clean then tokenise, which is what the app should call. */
    fun encode(text: String): Result = tokenize(clean(text))

    fun tokenize(text: String): Result {
        val ids = ArrayList<Int>(text.length * 2 + 1)
        val dropped = ArrayList<Char>()
        ids.add(blankId)
        var i = 0
        while (i < text.length) {
            var matched = 0
            var id = -1
            val limit = minOf(maxTokenLength, text.length - i)
            for (len in limit downTo 1) {
                val candidate = text.substring(i, i + len)
                val found = vocab[candidate]
                if (found != null) {
                    matched = len
                    id = found
                    break
                }
            }
            if (matched == 0) {
                dropped.add(text[i])
                i += 1
                continue
            }
            ids.add(id)
            ids.add(blankId)
            i += matched
        }
        return Result(ids.toIntArray(), dropped)
    }

    companion object {
        /** Parses `symbol<TAB>id` lines, one per vocabulary entry. */
        fun fromText(text: String, blankId: Int): CoquiTeluguTokenizer {
            val vocab = HashMap<String, Int>()
            var maxLen = 1
            for (line in text.lineSequence()) {
                if (line.isBlank()) continue
                val tab = line.lastIndexOf('\t')
                if (tab <= 0) continue
                val symbol = line.substring(0, tab)
                val id = line.substring(tab + 1).trim().toIntOrNull() ?: continue
                vocab[symbol] = id
                if (symbol.length > maxLen) maxLen = symbol.length
            }
            return CoquiTeluguTokenizer(vocab, blankId, maxLen)
        }

        fun fromAssets(assets: AssetManager, path: String = "voice/coqui-te/vocab.txt", blankId: Int = 83): CoquiTeluguTokenizer =
            fromText(assets.open(path).bufferedReader().use { it.readText() }, blankId)
    }
}
