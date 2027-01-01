# Neptune Core login bridge — API 1

Available from Neptune Core v1.0.0-dev.3. The extension ID is `neptune_core`. This is an optional host integration: all other extensions continue using Echo's native LoginClient unchanged. Older hosts keep the existing selector and native account UI.

## Public JVM contract

Call these methods on the loaded extension instance (ADNeptuneCore inherits them). Detect the exact extension ID first and require API version 1. Methods use the existing shared Echo common types; no new common dependency is needed.

| Method | Return type | Behavior |
| --- | --- | --- |
| `coreLoginApiVersion()` | `Int` | 1 |
| `coreLoginProviders()` | `Map<String, String>` | Ordered ID → display name of providers requiring login |
| `coreLoginConnectedProviders()` | `Set<String>` | IDs with a committed stored account (not a remote token validity check) |
| `coreLoginClient(providerId: String)` | `LoginClient?` | Provider-bound native WebView and/or CustomInput wrapper; null for an already connected or unknown provider |
| `coreLoginWithoutProvider(providerId: String)` | `User?` | Replacement composite account with only this provider removed, or null if none remain; does not change runtime or storage |
| `coreLoginCancel(providerId: String)` | `Unit` | Reapply the committed credentials for that provider after a cancelled/failed login |
| `coreLoginSetHostManaged(enabled: Boolean)` | `Unit` | Hide the legacy selector for a host that renders the new account section; per-instance, not a persisted setting |

Provider IDs: `spotify`, `deezer`, `Youtube_music`, `soundcloud`. Neptune (`neptune`) is the personal catalog and requires no account. Tidal is not included.

## Host workflow

1. Wait until the extension's normal stored account has been restored through `setLoginUser`. Check exact ID and API version, then call `coreLoginSetHostManaged(true)` before rendering settings. If discovery fails, leave the original native UI and selector in place.
2. Render one row per provider, plus a no-login Neptune catalog row. Query `coreLoginConnectedProviders()` after every completed account operation. Connected rows must not open login.
3. For an unconnected row, obtain `coreLoginClient(id)` and use the existing native login screen with that bound client (test for WebView and CustomInput separately; Deezer supports both). Do not use the outer NeptuneCore LoginClient for these operations. The returned wrapper is bound to the exact provider for the whole dialog, independent of any legacy setting.
4. On successful login, the native callback returns a composite `User` with ID `neptune_core_profile`. Save/upsert that user using the existing host account store, select it, and apply it through the outer NeptuneCore's `setLoginUser`. Do not save an individual provider user as a separate extension account or persist the sanitized value returned by `getCurrentUser()`. On cancel/error before commit, call `coreLoginCancel(id)`.
5. For disconnect, call `coreLoginWithoutProvider(id)`. Persist/replace the returned composite user and apply through the outer NeptuneCore. If null, remove the composite account and apply `setLoginUser(null)`. Never delete other provider sessions. This disconnects locally; it does not revoke the provider's remote token.
6. Serialize account mutations and login dialogs for each Core instance, including account restoration and persistence; apply/await each commit before the next operation. Do not retain a wrapper after its dialog finishes. Refresh rows only after the commit is applied.

The public status methods contain no credentials. The composite `User.extras` contains private provider sessions and must only be passed to the existing host account store and extension; do not log, expose or send it elsewhere. The dev.1/dev.2 composite profile format is retained without migration or re-login.

Reflection example (Kotlin): call `instance.javaClass.getMethod("coreLoginApiVersion").invoke(instance)` after checking extension ID; for a provider call `getMethod("coreLoginClient", String::class.java).invoke(instance, providerId) as? LoginClient`. The host must implement the workflow above; this document does not modify the application.
