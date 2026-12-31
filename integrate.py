"""Build Neptune Core from locked sources in a disposable directory."""
from pathlib import Path
import subprocess as sp
import shutil

PINS = {
    "combine": "50495549885f9db604c9b8c309e72e01196eb4d5",
    "spotify": "edd3d2f7a9ff4b9cf9bef8773e5960ab5125ed13",
    "deezer": "1f30a516f7ce294dfd6272653cab4b064a77d3e1",
    "ytmusic": "e58924e21829d62aaec6ee79a3327bd5964b416b",
    "soundcloud": "26d64f03eb6b286943d7603ea8531f2d97ea3af5"
}
ROOT = Path('work').resolve()
ROOT.mkdir(exist_ok=False)
for name, revision in PINS.items():
    folder = ROOT / name
    sp.run(['git', 'init', '-q', str(folder)], check=True)
    remote = f'https://github.com/thenewgessiko/echo-{name}-extension.git'
    sp.run(['git', 'fetch', '--depth=1', remote, revision], cwd=folder, check=True)
    sp.run(['git', 'checkout', '--detach', revision], cwd=folder, check=True)

core = ROOT / 'combine'
libs = core / 'ext/libs'
libs.mkdir(exist_ok=True)
for name in list(PINS)[1:]:
    folder = ROOT / name
    sp.run(['bash','gradlew',':ext:shadowJar','--no-daemon','--console=plain'],cwd=folder,check=True)
    jar, = (folder / 'ext/build/libs').glob('*.jar')
    shutil.copyfile(jar, libs / (name+'.jar'))

with (core / 'ext/build.gradle.kts').open('a') as f:
    f.write('''
dependencies { implementation(fileTree("libs") { include("*.jar") }) }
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
replace('this.settings = settings','this.settings = settings\n        providers.configure(settings)')
replace('instance.value().getOrThrow() as T','client as T')
replace('instance.value().getOrNull() as? T','client as? T')
replace('"echo_combine"','"neptune_core"')
replace('val streamExtensions = extensions','val streamExtensions = extensions.drop(1)')
replace('val extIds = extensions.map','val extIds = extensions.take(1).map')
replace('val extNames = extensions.map','val extNames = extensions.take(1).map')
replace('return getSelectedExtension(KEY_METADATA_EXT)','return providers.all.first()')
replace('val id = runCatching { settings.getString(key) }.getOrNull()', 'val id = runCatching { settings.getString(key) }.getOrNull() ?: providers.all.getOrNull(i + 1)?.id')
main.write_text(s)
(src/'NeptuneCore.kt').write_text('''package dev.brahmkshatriya.echo.extension

import dev.brahmkshatriya.echo.extension.engine.CombineExtension
import dev.brahmkshatriya.echo.common.clients.ExtensionClient
import dev.brahmkshatriya.echo.common.clients.LoginClient
import dev.brahmkshatriya.echo.common.models.User
import dev.brahmkshatriya.echo.common.providers.GlobalSettingsProvider
import dev.brahmkshatriya.echo.common.settings.Settings
import java.lang.reflect.Proxy
import java.lang.reflect.InvocationTargetException

internal class LocalMusic(val id: String, val name: String, val client: ExtensionClient)

internal class CoreProviders {
    val spotify = SpotifyExtension()
    val deezer = DeezerExtension()
    val youtube = YoutubeExtension()
    val soundcloud = SoundCloudExtension()
    val all = listOf(
        LocalMusic("spotify", "Spotify", spotify),
        LocalMusic("deezer", "Deezer", deezer),
        LocalMusic("Youtube_music", "YouTube Music", youtube),
        LocalMusic("soundcloud", "SoundCloud", soundcloud)
    )

    fun configure(settings: Settings) {
        all.forEach { provider ->
            val isolated = scoped(settings, provider.id)
            (provider.client as? GlobalSettingsProvider)?.setGlobalSettings(isolated)
            provider.client.setSettings(isolated)
        }
    }

    private fun scoped(base: Settings, id: String): Settings {
        val type = Settings::class.java
        return Proxy.newProxyInstance(type.classLoader, arrayOf(type)) { _, method, args ->
            val params = args?.mapIndexed { index, value ->
                if (index == 0 && value is String) "neptune.$id.$value" else value
            }?.toTypedArray() ?: emptyArray()
            try {
                method.invoke(base, *params)
            } catch (e: InvocationTargetException) {
                throw e.targetException
            }
        } as Settings
    }
}

class NeptuneCore : CombineExtension(), LoginClient.WebView {
    override val webViewRequest get() = providers.spotify.webViewRequest
    override fun setLoginUser(user: User?) = providers.spotify.setLoginUser(user)
    override suspend fun getCurrentUser(): User? = providers.spotify.getCurrentUser()
    override suspend fun onInitialize() {
        providers.soundcloud.onInitialize()
    }
}
''')
with (core/'gradle.properties').open('a') as f:
    f.write('''
extId=neptune_core
extClass=NeptuneCore
extName=Neptune Core
extVersionName=v1.0.0-dev.1
extDescription=Spotify metadata with Deezer, YouTube Music and SoundCloud audio
extRepoUrl=https://github.com/thenewgessiko/neptune-core-extension
extUpdateUrl=
''')
sp.run(['bash','gradlew',':app:assembleDebug','--no-daemon','--console=plain'],cwd=core,check=True)
shutil.copyfile(core/'app/build/outputs/apk/debug/app-debug.apk','neptune_core-v1.0.0-dev.1.eapk')
