"""Build Neptune Core from locked sources in a disposable directory."""
from pathlib import Path
import subprocess as sp
import shutil

PINS = {
    "combine": "2f9f66887ceb11531de81f1bbbd2fb8d3bd073ec",
    "spotify": "edd3d2f7a9ff4b9cf9bef8773e5960ab5125ed13",
    "deezer": "1f30a516f7ce294dfd6272653cab4b064a77d3e1",
    "ytmusic": "e58924e21829d62aaec6ee79a3327bd5964b416b",
    "soundcloud": "26d64f03eb6b286943d7603ea8531f2d97ea3af5",
    "neptune": "7e48a3a1659a87b26fc55ce064b772773271e68f"
}
ROOT = Path('work').resolve()
ROOT.mkdir(exist_ok=False)
for name, revision in PINS.items():
    folder = ROOT / name
    sp.run(['git', 'init', '-q', str(folder)], check=True)
    remote = ('https://github.com/thenewgessiko/neptune-echo-extension.git'
              if name == 'neptune' else f'https://github.com/thenewgessiko/echo-{name}-extension.git')
    sp.run(['git', 'fetch', '--depth=1', remote, revision], cwd=folder, check=True)
    sp.run(['git', 'checkout', '--detach', revision], cwd=folder, check=True)

# Restrict dev.toastbits to the verified offline repository.
from hashlib import sha256
from zipfile import ZipFile
vendor = Path(__file__).resolve().parent / 'vendor'
checks = {
    'ytm-kt-0.4.3.module':'5a24b8addae934a2f901e597b95dc51341c3dceb3390b8fc4192b04585a81bc5',
    'ytm-kt-0.4.3.pom':'61e0c583f8061254280bd0b47f147e598c640d30aa4c9c039231b71324087278',
    'ytm-kt-jvm-0.4.3.pom':'b1851a789b492d11b6ac57feb45325d88ad6a5d7254c8d1053322294a4d832a4',
    'ytm-kt-jvm-0.4.3.module':'f6e1657dfa611b1f6ea78bc09b5063d39b815d9a84c9b8686ef43d03a566e79f',
    'ytm-kt-jvm-0.4.3.jar':'1e76e7eca5d57bbb4784874d71fd686d4ad61a0568d2e36df6756f9255ad1694',
}
local = ROOT / 'ytmusic/offline'
with ZipFile(vendor/'7a778e63-3c9a-4b3c-b1da-8cd3217eca69') as archive:
    for filename, digest in checks.items():
        module = filename.split('-0.4.3')[0]
        relative = f'dev/toastbits/{module}/0.4.3/{filename}'
        data = archive.read(relative)
        if sha256(data).hexdigest() != digest:
            raise ValueError('Checksum mismatch: '+filename)
        dest = local / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        print('Verified', filename)
settings = ROOT/'ytmusic/settings.gradle.kts'
old = 'maven { url = uri("https://maven.toastbits.dev") }'
if old not in settings.read_text(): raise ValueError('YTM settings changed')
settings.write_text(settings.read_text().replace(old, '''exclusiveContent {
            forRepository { maven { url = uri("offline") } }
            filter { includeGroup("dev.toastbits") }
        }'''))
notice = ROOT/'combine/app/src/main/assets/LICENSE-ytm-kt.txt'
notice.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(vendor/notice.name, notice)

core = ROOT / 'combine'
catalog = core/'gradle/libs.versions.toml'
catalog.write_text(catalog.read_text().replace('kotlin = "2.2.10"','kotlin = "2.4.10"'))
libs = core / 'ext/libs'
libs.mkdir(exist_ok=True)
# Add snapshot-only bridges in the disposable provider checkouts. Native collectors keep
# their original reports, counters, limits and request instrumentation.
pkg = 'dev.brahmkshatriya.echo.extension'
def patch_provider(name, klass, old, new):
    path = ROOT/name/'ext/src/main/java'/pkg.replace('.', '/')/(klass+'.kt')
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError('Unexpected '+name+' diagnostic bridge anchor: '+old)
    path.write_text(text.replace(old, new, 1))

patch_provider('spotify', 'SpotifyExtension', '    private fun freshDiagnosticReport()', '''    fun coreDiagnosticSnapshot(): String = freshDiagnosticReport()

    private fun freshDiagnosticReport()''')
patch_provider('deezer', 'DeezerExtension', '    private fun diagnosticReport()', '''    fun coreDiagnosticSnapshot(): String {
        session.syncDiagnostics()
        return diagnosticReport()
    }

    private fun diagnosticReport()''')
patch_provider('ytmusic', 'YoutubeExtension', '    private suspend fun runDiagnosticAction(export: Boolean)', '''    fun coreDiagnosticSnapshot(): String {
        syncDiagnostics()
        return YouTubeDiagnostics.report(api.user_auth_state != null, diagnosticLocale(), warmupSnapshot(),
            validationEnabled = settings.getBoolean("ytmusic_stream_validation") != false,
            recoveryEnabled = settings.getBoolean("ytmusic_stream_recovery") != false,
            audioPreference = AudioSourcePreference.from(settings.getBoolean(AudioSourcePreference.SINGLE_KEY),
                settings.getString(AudioSourcePreference.ITAG_KEY)))
    }

    private suspend fun runDiagnosticAction(export: Boolean)''')
patch_provider('soundcloud', 'SoundCloudExtension', '    private fun report() = diagnostics.report', '''    fun coreDiagnosticSnapshot(): String {
        syncDiagnostics()
        return report()
    }

    private fun report() = diagnostics.report''')
# Neptune has no standalone collector at this revision. Instrument only existing calls.
patch_provider('neptune', 'NeptuneExtension', '    private var preferences: Settings? = null', '''    private var preferences: Settings? = null
    private val diagnosticStarted = System.nanoTime()
    private val diagnosticLock = Any()
    private val diagnosticCounts = linkedMapOf<String, Long>()
    private val diagnosticEvents = ArrayDeque<String>()
    private var diagnosticActive = 0
    private var diagnosticPeak = 0

    private fun diagnosticCount(key: String) {
        diagnosticCounts[key] = (diagnosticCounts[key] ?: 0L) + 1L
    }

    private suspend fun <T> observeCoreDiagnostic(stage: String, block: suspend () -> T): T {
        if (preferences?.getBoolean("core_neptune_diagnostics") != true) return block()
        val started = System.nanoTime()
        synchronized(diagnosticLock) {
            diagnosticCount("$stage requests")
            diagnosticActive++
            diagnosticPeak = maxOf(diagnosticPeak, diagnosticActive)
        }
        var outcome = "success"
        try {
            return block()
        } catch (e: CancellationException) {
            outcome = "cancelled"
            throw e
        } catch (e: Exception) {
            outcome = "errors"
            throw e
        } finally {
            synchronized(diagnosticLock) {
                diagnosticActive--
                diagnosticCount("$stage $outcome")
                if (diagnosticEvents.size >= 100) diagnosticEvents.removeFirst()
                diagnosticEvents.addLast("$stage $outcome elapsedMs=${(System.nanoTime() - started) / 1000000}")
            }
        }
    }

    fun coreDiagnosticSnapshot(): String = synchronized(diagnosticLock) {
        buildString {
            appendLine("Neptune Diagnostic Report")
            appendLine("Diagnostics schema: 1")
            appendLine("Session seconds: ${(System.nanoTime() - diagnosticStarted) / 1000000000}")
            appendLine("Active observations: $diagnosticActive; peak: $diagnosticPeak")
            for (stage in listOf("catalog", "audio")) {
                for (field in listOf("requests", "success", "errors", "cancelled")) {
                    val key = "$stage $field"
                    appendLine("$key: ${diagnosticCounts[key] ?: 0L}")
                }
            }
            appendLine("Recent events (${diagnosticEvents.size}/100)")
            diagnosticEvents.forEach { appendLine(it) }
        }
    }''')
patch_provider('neptune', 'NeptuneExtension', '    private suspend fun catalog(category: String = "flac"): List<Track> {', '''    private suspend fun catalog(category: String = "flac"): List<Track> =
        observeCoreDiagnostic("catalog") { catalogInternal(category) }

    private suspend fun catalogInternal(category: String): List<Track> {''')
patch_provider('neptune', 'NeptuneExtension', '    override suspend fun loadStreamableMedia(streamable: Streamable, isDownload: Boolean): Streamable.Media {', '''    override suspend fun loadStreamableMedia(streamable: Streamable, isDownload: Boolean): Streamable.Media =
        observeCoreDiagnostic("audio") { loadStreamableMediaInternal(streamable) }

    private suspend fun loadStreamableMediaInternal(streamable: Streamable): Streamable.Media {''')

def build_provider(name):
    cached = Path('provider-cache')/(name+'-'+PINS[name]+('-diag5.jar' if name == 'neptune' else '-diag4.jar'))
    if cached.is_file():
        shutil.copyfile(cached, libs/(name+'.jar'))
        return
    folder = ROOT / name
    sp.run(['bash','gradlew',':ext:shadowJar','--max-workers=2','--no-daemon','--console=plain'],cwd=folder,check=True)
    jar, = (folder / 'ext/build/libs').glob('*-all.jar')
    cached.parent.mkdir(exist_ok=True)
    shutil.copyfile(jar,cached)
    shutil.copyfile(jar, libs / (name+'.jar'))

from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=2) as pool:
    list(pool.map(build_provider, list(PINS)[1:]))

with (core / 'ext/build.gradle.kts').open('a') as f:
    f.write('''
dependencies { implementation(fileTree("libs") { include("*.jar") }) }
// Standalone Combine tests target its MusicExtensionsProvider, which is not used by Core.
// Run Core-specific unit tests from an isolated source set in this generated project.
kotlin.sourceSets.named("test") { kotlin.setSrcDirs(listOf("src/coreTest/kotlin")) }
sourceSets.named("test") { java.setSrcDirs(emptyList<String>()) }
''')

pkg = 'dev.brahmkshatriya.echo.extension'
src = core / 'ext/src/main/java' / pkg.replace('.', '/')
# Keep Combine resources separate from Spotify's Localization and DiagnosticLabels.
for path in src.rglob('*.kt'):
    text = path.read_text().replace(pkg, pkg+'.engine')
    path.write_text(text)
main = src / 'CombineExtension.kt'
s = main.read_text()
def replace(old,new):
    global s
    if old not in s:
        raise ValueError('Unexpected Combine source: '+old)
    s = s.replace(old,new)
replace('import dev.brahmkshatriya.echo.common.MusicExtension', 'import '+pkg+'.LocalMusic as MusicExtension\nimport '+pkg+'.CoreProviders')
replace('import dev.brahmkshatriya.echo.common.providers.MusicExtensionsProvider','')
replace('ExtensionClient, MusicExtensionsProvider,','ExtensionClient,')
s = s[:s.index('    // --- MusicExtensionsProvider ---')] + '''    internal val providers = CoreProviders()
    private fun awaitExtensions() = providers.all

''' + s[s.index('    private suspend fun getMetadataExtension'):]
replace('this.settings = settings','this.settings = settings\n        providers.configure(settings)\n        dev.brahmkshatriya.echo.extension.CoreDefaults.initialize(settings)')
replace('instance.value().getOrThrow() as T','client as T')
replace('instance.value().getOrNull() as? T','client as? T')
replace('"echo_combine"','"neptune_core"')
replace('val streamExtensions = extensions','val streamExtensions = extensions.drop(1)')
replace('val extIds = extensions.map','val extIds = extensions.take(1).map')
replace('val extNames = extensions.map','val extNames = extensions.take(1).map')
replace('return getSelectedExtension(KEY_METADATA_EXT)','return providers.all.first()')
replace('private fun freshDiagnosticReport(): String', 'protected open fun freshDiagnosticReport(): String')
replace('Combine Diagnostic Report v1.0.9', 'Core Engine')
replace('println("CombineDEV $event")', 'println("NeptuneCoreDEV $event")')
replace('Combine diagnostics:', 'Neptune Core diagnostics:')
replace('val event = "${System.currentTimeMillis()} $message"', 'val event = "${System.currentTimeMillis()} ${dev.brahmkshatriya.echo.extension.CoreDiagnostics.sanitize(message)}"')
replace("val detail = cause.message?.replace(Regex(\"\\\\s+\"), \" \")?.take(160) ?: \"(no message)\"", "val detail = errorCategory(cause)")
# Extract the upstream hydration logic without changing its flow, so Core can test it in isolation.
replace(r'''        // Playback can request a feed directly from a lightweight Spotify artist/user.
        // Spotify's feed reader requires the raw overview populated by loadArtist.
        val needsOverview = provider.id.equals("spotify", ignoreCase = true) &&
            (artist.id.startsWith("spotify:artist:") || artist.id.startsWith("spotify:user:")) &&
            artist.extras["raw"].isNullOrBlank()
        val resolved = if (needsOverview) observe("metadata spotify artist feed hydration") {
            client.loadArtist(artist).also {
                check(!it.extras["raw"].isNullOrBlank()) {
                    "Combine: Spotify artist overview is missing from the loaded artist."
                }
            }
        } else artist
        return filterPodcastFeed(client.loadFeed(resolved))
    }''', r'''        return filterPodcastFeed(loadArtistFeedWithHydration(provider.id, artist, client::loadArtist, client::loadFeed) { hydrate ->
            observe("metadata spotify artist feed hydration", hydrate)
        })
    }''')
s += r'''
// Same Spotify artist/user hydration behavior as Combine hotfix c113e07.
internal suspend fun loadArtistFeedWithHydration(
    providerId: String,
    artist: Artist,
    loadArtist: suspend (Artist) -> Artist,
    loadFeed: suspend (Artist) -> Feed<Shelf>,
    observeHydration: suspend (suspend () -> Artist) -> Artist = { it() }
): Feed<Shelf> {
    val needsOverview = providerId.equals("spotify", ignoreCase = true) &&
        (artist.id.startsWith("spotify:artist:") || artist.id.startsWith("spotify:user:")) &&
        artist.extras["raw"].isNullOrBlank()
    val resolved = if (needsOverview) observeHydration {
        loadArtist(artist).also {
            check(!it.extras["raw"].isNullOrBlank()) {
                "Neptune Core: Spotify artist overview is missing from the loaded artist."
            }
        }
    } else artist
    return loadFeed(resolved)
}
'''
main.write_text(s)
# Preserve the original approved logo, without resampling or changing its colors.
logo = Path(__file__).resolve().parent / 'neptune-core.png'
if sha256(logo.read_bytes()).hexdigest() != 'ac6dd25c4d0d9f46ae4f5b72f7782b4d7f146644242dacb26d0280d0a770a9e9':
    raise ValueError('Neptune Core logo checksum mismatch')
icon = core/'app/src/main/res/drawable-nodpi/neptune_core_logo.png'
icon.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(logo, icon)
manifest = core/'app/src/main/AndroidManifest.xml'
manifest.write_text(manifest.read_text().replace('@mipmap/echo_combine_logo', '@drawable/neptune_core_logo'))
android_build = core/'app/build.gradle.kts'
android_build.write_text(android_build.read_text().replace('val verCode = gitCount', 'val verCode = 6').replace('isMinifyEnabled = true', 'isMinifyEnabled = name != "debug"') + '''
dependencies { implementation("com.google.re2j:re2j:1.7") }
''')
wrapper = core/'app/src/main/java/dev/brahmkshatriya/echo/extension/ADCombineExtension.kt'
entry = 'class ADCombineExtension : CombineExtension()'
if entry not in wrapper.read_text(): raise ValueError('Android entry changed')
wrapper.write_text(wrapper.read_text().replace(entry, 'class ADNeptuneCore : NeptuneCore()'))
(src/'CoreDiagnostics.kt').write_text(r'''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.common.settings.Settings

internal object CoreDefaults {
    private const val metadataKey = "metadata_extension"
    private const val streamKey = "stream_extension"
    private const val marker = "core_defaults"
    val defaultProviders = listOf("deezer", "Youtube_music", "soundcloud", "neptune")
    fun initialize(settings: Settings) {
        if (settings.getString(marker) != null) return
        if (settings.getString(metadataKey) == null) settings.putString(metadataKey, "spotify")
        val hasSelection = (0..9).any { index ->
            val key = if (index == 0) streamKey else "${streamKey}_$index"
            runCatching { settings.getString(key) }.getOrNull() != null
        } || !runCatching { settings.getStringSet(streamKey) }.getOrNull().isNullOrEmpty()
        if (!hasSelection) defaultProviders.forEachIndexed { index, id ->
            settings.putString(if (index == 0) streamKey else "${streamKey}_$index", id)
        }
        // Priority Mode is intentionally not written: its original default is false.
        settings.putString(marker, "2")
    }
}

internal object CoreDiagnostics {
    private val credentials = Regex("""(?i)\b(?:authorization|proxy-authorization|cookie|set-cookie|(?:access|refresh|client|oauth|auth)[_ -]?token|token|password|passwd|arl|sp_dc|sp_key|sid)\s*[:=]\s*[^\r\n]*""")
    private val bearer = Regex("""(?i)\bBearer\s+[^\s,;]+""")
    private val urls = Regex("""(?i)https?://[^\s<>"']+""")
    fun sanitize(text: String): String = urls.replace(bearer.replace(credentials.replace(text, "[credential redacted]"), "[credential redacted]"), "[URL redacted]")

    fun report(core: String, snapshots: List<Pair<String, () -> String>>): String = buildString {
        appendLine("Neptune Core Diagnostic Report v1.0.0")
        appendLine(sanitize(core.trim()))
        for ((name, snapshot) in snapshots) {
            appendLine()
            appendLine("=== $name ===")
            // One unavailable provider must never prevent access to the other reports.
            val report = try { snapshot() } catch (_: Exception) { "Diagnostic snapshot unavailable" }
            appendLine(sanitize(report.ifBlank { "No diagnostic data available" }.trim()))
        }
    }.trimEnd()
}
''')
(src/'NeptuneCore.kt').write_text('''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.common.clients.ExtensionClient
import dev.brahmkshatriya.echo.common.clients.LoginClient
import dev.brahmkshatriya.echo.common.models.User
import dev.brahmkshatriya.echo.common.providers.GlobalSettingsProvider
import dev.brahmkshatriya.echo.common.settings.Settings
import dev.brahmkshatriya.echo.common.helpers.WebViewRequest
import dev.brahmkshatriya.echo.common.models.NetworkRequest
import dev.brahmkshatriya.echo.common.settings.Setting
import dev.brahmkshatriya.echo.common.settings.SettingList
import dev.brahmkshatriya.echo.common.settings.SettingCategory
import dev.brahmkshatriya.echo.common.settings.SettingSwitch
import kotlinx.serialization.json.Json
import kotlinx.serialization.encodeToString
import kotlinx.serialization.decodeFromString
import dev.brahmkshatriya.echo.extension.engine.CombineExtension

internal class LocalMusic(val id: String, val name: String, val client: ExtensionClient)

internal class CoreProviders {
    val spotify = SpotifyExtension()
    val deezer = DeezerExtension()
    val youtube = YoutubeExtension()
    val soundcloud = SoundCloudExtension()
    val neptune = NeptuneExtension()
    val all = listOf(
        LocalMusic("spotify", "Spotify", spotify),
        LocalMusic("deezer", "Deezer", deezer),
        LocalMusic("Youtube_music", "YouTube Music", youtube),
        LocalMusic("soundcloud", "SoundCloud", soundcloud),
        LocalMusic("neptune", "Neptune", neptune)
    )
    val loginProviders = all.filter { it.client is LoginClient }
    fun diagnosticReport(core: String): String = CoreDiagnostics.report(core, listOf(
        "Spotify" to { spotify.coreDiagnosticSnapshot() },
        "Deezer" to { deezer.coreDiagnosticSnapshot() },
        "YouTube Music" to { youtube.coreDiagnosticSnapshot() },
        "SoundCloud" to { soundcloud.coreDiagnosticSnapshot() },
        "Neptune" to { neptune.coreDiagnosticSnapshot() }
    ))

    fun configure(settings: Settings) {
        all.forEach { provider ->
            val isolated = scoped(settings, provider.id)
            (provider.client as? GlobalSettingsProvider)?.setGlobalSettings(isolated)
            provider.client.setSettings(isolated)
        }
    }

    private fun scoped(base: Settings, id: String): Settings = object : Settings {
        private fun scope(key: String) = "neptune.$id.$key"
        override fun getString(key: String) = base.getString(scope(key))
        override fun putString(key: String, value: String?) = base.putString(scope(key), value)
        override fun getStringSet(key: String) = base.getStringSet(scope(key))
        override fun putStringSet(key: String, value: Set<String>?) = base.putStringSet(scope(key), value)
        override fun getInt(key: String) = base.getInt(scope(key))
        override fun putInt(key: String, value: Int?) = base.putInt(scope(key), value)
        override fun getBoolean(key: String): Boolean? {
            val diagnosticsKey = when (id) {
                "spotify" -> "spotify_diagnostics"
                "deezer" -> "deezer_diagnostics"
                "Youtube_music" -> "ytmusic_diagnostics"
                "soundcloud" -> "soundcloud_diagnostics"
                "neptune" -> "core_neptune_diagnostics"
                else -> null
            }
            return if (key == diagnosticsKey) base.getBoolean("combine_diagnostics") == true
                else base.getBoolean(scope(key))
        }
        override fun putBoolean(key: String, value: Boolean?) = base.putBoolean(scope(key), value)
    }
}

// The state contains only committed accounts. Candidate login/logout results do not mutate it.
internal class CoreAccounts(private val names: Map<String, String>) {
    @Volatile private var current = emptyMap<String, User>()

    fun snapshot(): Map<String, User> = current
    fun connected(): Set<String> = current.keys.toSet()
    fun apply(next: Map<String, User>) { current = next.toMap() }

    fun decode(profile: User?): Map<String, User> {
        if (profile == null) return emptyMap()
        require(profile.id == "neptune_core_profile") { "Invalid Neptune Core account" }
        return names.keys.mapNotNull { id ->
            val encoded = profile.extras[id] ?: return@mapNotNull null
            val user = try { Json.decodeFromString<User>(encoded) }
            catch (_: Exception) { throw IllegalArgumentException("Invalid stored session for $id") }
            id to user
        }.toMap()
    }

    private fun profile(users: Map<String, User>, privatePayload: Boolean): User? {
        if (users.isEmpty()) return null
        return User("neptune_core_profile", "Neptune Core",
            subtitle = names.keys.filter { it in users }.joinToString { names.getValue(it) },
            extras = if (privatePayload) users.mapValues { Json.encodeToString(it.value) } else emptyMap())
    }

    fun merged(id: String, users: List<User>?): List<User>? {
        require(id in names) { "Unknown login provider" }
        val before = current
        return users?.map { requireNotNull(profile(before + (id to it), true)) }
    }

    fun without(id: String): User? {
        require(id in names) { "Unknown login provider" }
        return profile(current - id, true)
    }

    fun publicProfile(): User? = profile(current, false)
}

open class NeptuneCore : CombineExtension(), LoginClient.WebView, LoginClient.CustomInput {
    private lateinit var preferences: Settings
    private val accounts = CoreAccounts(providers.loginProviders.associate { it.id to it.name })
    @Volatile private var hostManagedLogin = false
    private val target get() = providers.loginProviders.firstOrNull {
        ::preferences.isInitialized && it.id == preferences.getString("core_login_provider")
    } ?: providers.loginProviders.first()

    override fun setSettings(settings: Settings) {
        preferences = settings
        super.setSettings(settings)
    }

    override fun freshDiagnosticReport(): String = providers.diagnosticReport(super.freshDiagnosticReport())

    override suspend fun getSettingItems(): List<Setting> {
        val legacy: List<Setting> = if (hostManagedLogin) emptyList() else listOf(
            SettingList("Login provider", "core_login_provider",
                "Select a service, then use Add account. Connected: " +
                    providers.loginProviders.filter { it.id in accounts.connected() }
                        .joinToString { it.name }.ifEmpty { "—" },
                providers.loginProviders.map { it.name }, providers.loginProviders.map { it.id }, 0)
        )
        return legacy + listOf(
            SettingCategory("Neptune catalog", "core_neptune_catalog", listOf(
                SettingSwitch("Enable Upcoming Releases / Spoilers", "neptune.neptune.show_previews",
                    "Show and play upcoming releases and spoilers from Neptune", false)
            ))
        ) + super.getSettingItems()
    }

    // Versioned host bridge. Only the exact neptune_core extension opts into it.
    fun coreLoginApiVersion(): Int = 1
    fun coreLoginProviders(): Map<String, String> = providers.loginProviders.associate { it.id to it.name }
    fun coreLoginConnectedProviders(): Set<String> = accounts.connected()
    fun coreLoginSetHostManaged(enabled: Boolean) { hostManagedLogin = enabled }
    fun coreLoginWithoutProvider(providerId: String): User? = accounts.without(providerId)

    @Synchronized fun coreLoginCancel(providerId: String) {
        val provider = requireNotNull(providers.loginProviders.firstOrNull { it.id == providerId }) {
            "Unknown login provider"
        }
        (provider.client as LoginClient).setLoginUser(accounts.snapshot()[providerId])
    }

    // Each adapter captures its own provider; changing the legacy selector cannot reroute it.
    // Connected providers return null, so a capable host must not open another login window.
    fun coreLoginClient(providerId: String): LoginClient? {
        val native = providers.loginProviders.firstOrNull { it.id == providerId }?.client ?: return null
        if (providerId in accounts.connected()) return null
        return when {
            native is LoginClient.WebView && native is LoginClient.CustomInput ->
                object : LoginClient.WebView, LoginClient.CustomInput {
                    override val webViewRequest get() = boundWebView(providerId, native.webViewRequest)
                    override val forms get() = native.forms
                    override suspend fun onLogin(key: String, data: Map<String, String?>): List<User> =
                        accounts.merged(providerId, native.onLogin(key, data)).orEmpty()
                    override fun setLoginUser(user: User?) = this@NeptuneCore.setLoginUser(user)
                    override suspend fun getCurrentUser(): User? = accounts.publicProfile()
                }
            native is LoginClient.WebView -> object : LoginClient.WebView {
                override val webViewRequest get() = boundWebView(providerId, native.webViewRequest)
                override fun setLoginUser(user: User?) = this@NeptuneCore.setLoginUser(user)
                override suspend fun getCurrentUser(): User? = accounts.publicProfile()
            }
            native is LoginClient.CustomInput -> object : LoginClient.CustomInput {
                override val forms get() = native.forms
                override suspend fun onLogin(key: String, data: Map<String, String?>): List<User> =
                    accounts.merged(providerId, native.onLogin(key, data)).orEmpty()
                override fun setLoginUser(user: User?) = this@NeptuneCore.setLoginUser(user)
                override suspend fun getCurrentUser(): User? = accounts.publicProfile()
            }
            else -> null
        }
    }

    private fun boundWebView(id: String, request: WebViewRequest<List<User>>): WebViewRequest<List<User>> =
        when (request) {
            is WebViewRequest.Cookie -> object : WebViewRequest.Cookie<List<User>> by request {
                override suspend fun onStop(url: NetworkRequest, cookie: String) =
                    accounts.merged(id, request.onStop(url, cookie))
            }
            is WebViewRequest.Headers -> object : WebViewRequest.Headers<List<User>> by request {
                override suspend fun onStop(requests: List<NetworkRequest>) =
                    accounts.merged(id, request.onStop(requests))
            }
            else -> error("Unsupported provider login")
        }

    // Compatibility path for older apps only; the new host uses coreLoginClient(id).
    override val webViewRequest: WebViewRequest<List<User>> get() {
        val selected = target
        return boundWebView(selected.id, (selected.client as LoginClient.WebView).webViewRequest)
    }
    override val forms get() = (target.client as? LoginClient.CustomInput)?.forms.orEmpty()
    override suspend fun onLogin(key: String, data: Map<String, String?>): List<User> {
        val selected = target
        val input = selected.client as? LoginClient.CustomInput ?: error("Provider has no custom login form")
        return accounts.merged(selected.id, input.onLogin(key, data)).orEmpty()
    }

    @Synchronized override fun setLoginUser(user: User?) {
        val next = accounts.decode(user)
        val before = accounts.snapshot()
        val touched = mutableListOf<LocalMusic>()
        try {
            for (p in providers.loginProviders) {
                if (user == null || next[p.id] != before[p.id]) {
                    touched.add(p)
                    (p.client as LoginClient).setLoginUser(next[p.id])
                }
            }
            accounts.apply(next)
        } catch (_: Exception) {
            for (p in touched.asReversed()) runCatching {
                (p.client as LoginClient).setLoginUser(before[p.id])
            }
            throw IllegalStateException("Unable to apply Neptune Core account")
        }
    }

    // Never expose provider session extras in the public current-user surface.
    override suspend fun getCurrentUser(): User? = accounts.publicProfile()

    override suspend fun onInitialize() {
        providers.soundcloud.onInitialize()
        providers.neptune.onInitialize()
    }
}
''')
core_test = core/'ext/src/coreTest/kotlin/dev/brahmkshatriya/echo/extension/CoreAccountsTest.kt'
core_test.parent.mkdir(parents=True, exist_ok=True)
core_test.write_text('''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.common.models.User
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.Assert.*
import org.junit.Test

class CoreAccountsTest {
    private val names = linkedMapOf("spotify" to "Spotify", "deezer" to "Deezer",
        "Youtube_music" to "YouTube Music", "soundcloud" to "SoundCloud")
    private val spotify = User("s", "Spotify test", extras = mapOf("fake_token" to "s-test"))
    private val deezer = User("d", "Deezer test", extras = mapOf("fake_token" to "d-test"))
    private val youtube = User("y", "YouTube test", extras = mapOf("fake_token" to "y-test"))

    @Test fun legacyDev2ProfileRestoresWithoutLeakingExtras() {
        val store = CoreAccounts(names)
        val legacy = User("neptune_core_profile", "Neptune Core", extras = mapOf(
            "spotify" to Json.encodeToString(spotify), "deezer" to Json.encodeToString(deezer)))
        store.apply(store.decode(legacy))
        assertEquals(setOf("spotify", "deezer"), store.connected())
        assertEquals(spotify, store.snapshot()["spotify"])
        val visible = requireNotNull(store.publicProfile())
        assertEquals("Spotify, Deezer", visible.subtitle)
        assertTrue(visible.extras.isEmpty())
    }

    @Test fun addLoginPreservesOtherProvidersUntilCommitted() {
        val store = CoreAccounts(names)
        store.apply(mapOf("spotify" to spotify, "deezer" to deezer))
        val candidate = requireNotNull(store.merged("Youtube_music", listOf(youtube))).single()
        assertEquals(setOf("spotify", "deezer"), store.connected())
        assertEquals("neptune_core_profile", candidate.id)
        store.apply(store.decode(candidate))
        assertEquals(mapOf("spotify" to spotify, "deezer" to deezer, "Youtube_music" to youtube), store.snapshot())
    }

    @Test fun disconnectOnlySelectedAndLastReturnsNull() {
        val store = CoreAccounts(names)
        store.apply(mapOf("spotify" to spotify, "deezer" to deezer))
        val replacement = requireNotNull(store.without("deezer"))
        assertEquals(setOf("spotify", "deezer"), store.connected())
        store.apply(store.decode(replacement))
        assertEquals(mapOf("spotify" to spotify), store.snapshot())
        assertNull(store.without("spotify"))
        store.apply(store.decode(null))
        assertTrue(store.connected().isEmpty())
        assertNull(store.publicProfile())
    }

    @Test fun cancelledAndEmptyResultsDoNotChangeAccounts() {
        val store = CoreAccounts(names)
        store.apply(mapOf("spotify" to spotify))
        assertNull(store.merged("deezer", null))
        assertTrue(requireNotNull(store.merged("deezer", emptyList())).isEmpty())
        assertEquals(mapOf("spotify" to spotify), store.snapshot())
        assertThrows(IllegalArgumentException::class.java) { store.without("neptune") }
        assertThrows(IllegalArgumentException::class.java) { store.merged("tidal", listOf(deezer)) }
    }

    @Test fun malformedStoredAccountIsRejectedWithoutReplacingState() {
        val store = CoreAccounts(names)
        store.apply(mapOf("spotify" to spotify))
        val malformed = User("neptune_core_profile", "Neptune Core", extras = mapOf("deezer" to "invalid-test-payload"))
        val failure = assertThrows(IllegalArgumentException::class.java) { store.decode(malformed) }
        assertEquals("Invalid stored session for deezer", failure.message)
        assertEquals(mapOf("spotify" to spotify), store.snapshot())
    }
}
''')
diagnostic_test = core_test.with_name('CoreDiagnosticsTest.kt')
diagnostic_test.write_text(r'''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.common.settings.Settings
import org.junit.Assert.*
import org.junit.Test

class CoreDiagnosticsTest {
    private class MemorySettings : Settings {
        private val data = mutableMapOf<String, Any?>()
        override fun getString(key: String) = data[key] as? String
        override fun putString(key: String, value: String?) { data[key] = value }
        @Suppress("UNCHECKED_CAST")
        override fun getStringSet(key: String) = data[key] as? Set<String>
        override fun putStringSet(key: String, value: Set<String>?) { data[key] = value }
        override fun getInt(key: String) = data[key] as? Int
        override fun putInt(key: String, value: Int?) { data[key] = value }
        override fun getBoolean(key: String) = data[key] as? Boolean
        override fun putBoolean(key: String, value: Boolean?) { data[key] = value }
    }

    @Test fun freshInstallationUsesApprovedProviderOrderWithoutEnablingPriority() {
        val settings = MemorySettings()
        CoreDefaults.initialize(settings)
        assertEquals("spotify", settings.getString("metadata_extension"))
        assertEquals(listOf("deezer", "Youtube_music", "soundcloud", "neptune"),
            listOf("stream_extension", "stream_extension_1", "stream_extension_2", "stream_extension_3").map { settings.getString(it) })
        assertNotEquals(true, settings.getBoolean("first_available"))
    }

    @Test fun subsequentInitializationPreservesUserOrderAndPriority() {
        val settings = MemorySettings()
        CoreDefaults.initialize(settings)
        settings.putString("stream_extension", "soundcloud")
        settings.putString("stream_extension_1", "none")
        settings.putBoolean("first_available", true)
        CoreDefaults.initialize(settings)
        assertEquals("soundcloud", settings.getString("stream_extension"))
        assertEquals("none", settings.getString("stream_extension_1"))
        assertEquals(true, settings.getBoolean("first_available"))
    }

    @Test fun preexistingChoiceWithoutMarkerIsPreserved() {
        val settings = MemorySettings()
        settings.putString("stream_extension", "none")
        CoreDefaults.initialize(settings)
        assertEquals("none", settings.getString("stream_extension"))
        assertNull(settings.getString("stream_extension_1"))
    }

    @Test fun unifiedReportRetainsProviderFieldsAndRedactsSecrets() {
        val report = CoreDiagnostics.report("Core Engine\nActive requests: 2", listOf(
            "Spotify" to { "Spotify Diagnostic Report\nSuccessful requests: 7\nAuthorization: Bearer fake-secret" },
            "Deezer" to { "HTTP calls: 8\nCookie: sp_dc=private-value" },
            "YouTube Music" to { "Stream resolution requests: 9" },
            "SoundCloud" to { "HTTP calls: 10" },
            "Neptune" to { "audio requests: 11\nhttps://example.test/secret?token=hidden" }
        ))
        assertTrue(report.startsWith("Neptune Core Diagnostic Report v1.0.0"))
        for (name in listOf("Spotify", "Deezer", "YouTube Music", "SoundCloud", "Neptune")) assertTrue(report.contains("=== $name ==="))
        for (metric in listOf("Active requests: 2", "Successful requests: 7", "HTTP calls: 8", "Stream resolution requests: 9", "HTTP calls: 10", "audio requests: 11")) assertTrue(report.contains(metric))
        for (secret in listOf("fake-secret", "private-value", "example.test", "hidden")) assertFalse(report.contains(secret))
    }

    @Test fun unavailableProviderCannotBreakUnifiedReport() {
        val report = CoreDiagnostics.report("Core Engine", listOf(
            "Spotify" to { error("private exception text") },
            "Deezer" to { "HTTP calls: 1" }
        ))
        assertTrue(report.contains("Diagnostic snapshot unavailable"))
        assertTrue(report.contains("HTTP calls: 1"))
        assertFalse(report.contains("private exception text"))
    }
}
''')
artist_feed_test = core_test.with_name('CoreArtistFeedTest.kt')
artist_feed_test.write_text(r'''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.common.models.Artist
import dev.brahmkshatriya.echo.common.models.Feed
import dev.brahmkshatriya.echo.common.models.Feed.Companion.toFeed
import dev.brahmkshatriya.echo.common.models.Shelf
import dev.brahmkshatriya.echo.common.models.Track
import dev.brahmkshatriya.echo.extension.engine.loadArtistFeedWithHydration
import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test

class CoreArtistFeedTest {
    private class FakeArtistProvider(private val requiresRaw: Boolean = true) {
        var artistLoads = 0
        var observations = 0
        var returnRaw = true
        var receivedArtist: Artist? = null
        val result = listOf<Shelf>(Shelf.Lists.Tracks("artist-tracks", "Songs", listOf(Track("result", "Test Track")))).toFeed()

        suspend fun loadArtist(artist: Artist): Artist {
            artistLoads++
            return if (returnRaw) artist.copy(extras = artist.extras + ("raw" to "overview")) else artist
        }

        suspend fun loadFeed(artist: Artist): Feed<Shelf> {
            receivedArtist = artist
            if (requiresRaw) check(!artist.extras["raw"].isNullOrBlank())
            return result
        }

        suspend fun feed(providerId: String, artist: Artist): Feed<Shelf> =
            loadArtistFeedWithHydration(providerId, artist, ::loadArtist, ::loadFeed) { hydrate ->
                observations++
                hydrate()
            }
    }

    @Test fun spotifyArtistAndUserFeedsHydrateLightweightItems() = runTest {
        val provider = FakeArtistProvider()
        for (artist in listOf(Artist("spotify:artist:test", "Artist"),
            Artist("spotify:user:test", "User", extras = mapOf("raw" to "")))) {
            assertSame(provider.result, provider.feed("spotify", artist))
            assertEquals(artist.id, provider.receivedArtist?.id)
            assertEquals("overview", provider.receivedArtist?.extras?.get("raw"))
        }
        assertEquals(2, provider.artistLoads)
        assertEquals(2, provider.observations)
    }

    @Test fun spotifyArtistFeedReusesExistingOverview() = runTest {
        val provider = FakeArtistProvider()
        val artist = Artist("spotify:artist:test", "Artist", extras = mapOf("raw" to "existing"))
        assertSame(provider.result, provider.feed("spotify", artist))
        assertEquals(artist, provider.receivedArtist)
        assertEquals(0, provider.artistLoads)
        assertEquals(0, provider.observations)
    }

    @Test fun otherMetadataArtistFeedsAreDelegatedWithoutHydration() = runTest {
        val provider = FakeArtistProvider(requiresRaw = false)
        val artist = Artist("other:artist:test", "Artist")
        assertSame(provider.result, provider.feed("metadata", artist))
        assertEquals(artist, provider.receivedArtist)
        assertEquals(0, provider.artistLoads)
        assertEquals(0, provider.observations)
    }

    @Test fun spotifyArtistFeedFailsClearlyIfOverviewIsStillMissing() = runTest {
        val provider = FakeArtistProvider().apply { returnRaw = false }
        val error = runCatching { provider.feed("spotify", Artist("spotify:artist:test", "Artist")) }.exceptionOrNull()
        assertTrue(error is IllegalStateException)
        assertTrue(error?.message.orEmpty().contains("Spotify artist overview is missing"))
        assertEquals(1, provider.artistLoads)
        assertEquals(1, provider.observations)
        assertNull(provider.receivedArtist)
    }
}
''')
with (core/'gradle.properties').open('a') as f:
    f.write('''
extId=neptune_core
extClass=ADNeptuneCore
extName=Neptune Core
extVersionName=v1.0.0
extIconUrl=https://github.com/thenewgessiko/neptune-core-extension/blob/4c68ca2d960c3245071c630220e2d30c4663f257/neptune-core.png?raw=true
extDescription=Spotify metadata with Deezer, YouTube Music, SoundCloud and Neptune audio
extRepoUrl=https://github.com/thenewgessiko/neptune-core-extension
extUpdateUrl=https://api.github.com/repos/thenewgessiko/neptune-core-extension/releases
''')
sp.run(['bash','gradlew',':ext:test',':app:assembleDebug','--no-daemon','--console=plain'],cwd=core,check=True)
shutil.copyfile(core/'app/build/outputs/apk/debug/app-debug.apk','neptune_core-v1.0.0.eapk')
