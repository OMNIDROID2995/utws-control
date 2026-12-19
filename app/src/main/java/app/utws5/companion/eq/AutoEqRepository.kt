package app.utws5.companion.eq

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class AutoEqEntry(
    val name: String,
    /** Pfad unterhalb von `results/`, bereits URL-kodiert. */
    val path: String,
    /** Messquelle samt Messaufbau, z. B. "crinacle · 711". */
    val source: String,
)

/**
 * Zugriff auf die AutoEq-Datenbank (github.com/jaakkopasanen/AutoEq). Der Index mit allen
 * vermessenen Kopfhörern wird einmal geladen und eine Woche lokal vorgehalten; das eigentliche
 * Profil ist die `ParametricEQ.txt` des Eintrags – zehn Filter, passend zu den zehn Bändern.
 */
class AutoEqRepository(private val cacheDir: File) {
    private val mutex = Mutex()
    private var entries: List<AutoEqEntry>? = null

    private val lineRegex = Regex("""^- \[(.+)]\(\./(.+)\) by (.+?)(?: on (.+))?$""")

    suspend fun search(query: String, limit: Int = 60): List<AutoEqEntry> {
        val tokens = query.lowercase().split(' ').filter { it.isNotBlank() }
        if (tokens.isEmpty()) return emptyList()
        val all = index()
        return withContext(Dispatchers.Default) {
            all.asSequence().filter { entry ->
                val haystack = entry.name.lowercase()
                tokens.all { it in haystack }
            }.take(limit).toList()
        }
    }

    suspend fun download(entry: AutoEqEntry): String = withContext(Dispatchers.IO) {
        val file = entry.path.substringAfterLast('/') + "%20ParametricEQ.txt"
        fetch("$BASE/${entry.path}/$file")
    }

    private suspend fun index(): List<AutoEqEntry> = mutex.withLock {
        entries ?: withContext(Dispatchers.IO) {
            val cache = File(cacheDir, "autoeq-index.md")
            val fresh = cache.exists() && System.currentTimeMillis() - cache.lastModified() < MAX_AGE_MS
            val text = if (fresh) cache.readText() else try {
                fetch("$BASE/INDEX.md").also { cache.writeText(it) }
            } catch (e: IOException) {
                // Offline: lieber ein alter Index als gar keiner.
                if (cache.exists()) cache.readText() else throw e
            }
            text.lineSequence().mapNotNull { line ->
                lineRegex.matchEntire(line.trim())?.destructured?.let { (name, path, source, rig) ->
                    AutoEqEntry(name, path, if (rig.isEmpty()) source else "$source · $rig")
                }
            }.toList()
        }.also { entries = it }
    }

    private fun fetch(url: String): String {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.connectTimeout = 10_000
        connection.readTimeout = 20_000
        try {
            if (connection.responseCode != 200) throw IOException("HTTP ${connection.responseCode}")
            return connection.inputStream.bufferedReader().use { it.readText() }
        } finally {
            connection.disconnect()
        }
    }

    private companion object {
        const val BASE = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results"
        const val MAX_AGE_MS = 7L * 24 * 60 * 60 * 1000
    }
}
