"""Build Neptune Core from locked sources in a disposable directory."""
from pathlib import Path
import subprocess as sp
import shutil

PINS = {
    "combine": "50495549885f9db604c9b8c309e72e01196eb4d5",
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
def build_provider(name):
    cached = Path('provider-cache')/(name+'-'+PINS[name]+'.jar')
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
replace('this.settings = settings','this.settings = settings\n        providers.configure(settings)\n        if (settings.getString("core_defaults") == null) {\n            settings.putString(KEY_STREAM_EXT, "deezer")\n            settings.putString(KEY_STREAM_EXT + "_1", "Youtube_music")\n            settings.putString(KEY_STREAM_EXT + "_2", "soundcloud")\n            settings.putString(KEY_STREAM_EXT + "_3", "neptune")\n            settings.putString("core_defaults", "2")\n        } else if (settings.getString("core_defaults") == "1") {\n            if (settings.getString(KEY_STREAM_EXT) == "deezer" &&\n                settings.getString(KEY_STREAM_EXT + "_1") == "Youtube_music" &&\n                settings.getString(KEY_STREAM_EXT + "_2") == "soundcloud" &&\n                settings.getString(KEY_STREAM_EXT + "_3") == null) {\n                settings.putString(KEY_STREAM_EXT + "_3", "neptune")\n            }\n            settings.putString("core_defaults", "2")\n        }')
replace('instance.value().getOrThrow() as T','client as T')
replace('instance.value().getOrNull() as? T','client as? T')
replace('"echo_combine"','"neptune_core"')
replace('val streamExtensions = extensions','val streamExtensions = extensions.drop(1)')
replace('val extIds = extensions.map','val extIds = extensions.take(1).map')
replace('val extNames = extensions.map','val extNames = extensions.take(1).map')
replace('return getSelectedExtension(KEY_METADATA_EXT)','return providers.all.first()')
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
android_build.write_text(android_build.read_text().replace('val verCode = gitCount', 'val verCode = 3').replace('isMinifyEnabled = true', 'isMinifyEnabled = name != "debug"') + '''
dependencies { implementation("com.google.re2j:re2j:1.7") }
''')
wrapper = core/'app/src/main/java/dev/brahmkshatriya/echo/extension/ADCombineExtension.kt'
entry = 'class ADCombineExtension : CombineExtension()'
if entry not in wrapper.read_text(): raise ValueError('Android entry changed')
wrapper.write_text(wrapper.read_text().replace(entry, 'class ADNeptuneCore : NeptuneCore()'))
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
        override fun getBoolean(key: String) = base.getBoolean(scope(key))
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
with (core/'gradle.properties').open('a') as f:
    f.write('''
extId=neptune_core
extClass=ADNeptuneCore
extName=Neptune Core
extVersionName=v1.0.0-dev.3
extIconUrl=https://raw.githubusercontent.com/thenewgessiko/neptune-core-extension/dev/neptune-core.png
extDescription=Spotify metadata with Deezer, YouTube Music, SoundCloud and Neptune audio
extRepoUrl=https://github.com/thenewgessiko/neptune-core-extension
extUpdateUrl=
''')
sp.run(['bash','gradlew',':ext:test',':app:assembleDebug','--no-daemon','--console=plain'],cwd=core,check=True)
shutil.copyfile(core/'app/build/outputs/apk/debug/app-debug.apk','neptune_core-v1.0.0-dev.3.eapk')
