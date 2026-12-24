package lk.eudora.ipersona

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import android.net.Uri as AUri
import lk.eudora.ipersona.ui.ConvTarget
import lk.eudora.ipersona.ui.ConversationScreen
import lk.eudora.ipersona.ui.CostsScreen
import lk.eudora.ipersona.ui.IPersonaTheme
import lk.eudora.ipersona.ui.LoginScreen
import lk.eudora.ipersona.ui.PeopleScreen
import lk.eudora.ipersona.ui.PersonScreen
import lk.eudora.ipersona.ui.app

class MainActivity : ComponentActivity() {
    /** A photo/video shared into iPersona from another app, waiting for a person to be picked. */
    val sharedMedia = mutableStateOf<Uri?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        takeShare(intent)
        setContent { IPersonaTheme { Root(this) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        takeShare(intent)
    }

    private fun takeShare(i: Intent?) {
        if (i?.action != Intent.ACTION_SEND) return
        val uri: Uri? = if (Build.VERSION.SDK_INT >= 33) i.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                        else @Suppress("DEPRECATION") i.getParcelableExtra(Intent.EXTRA_STREAM)
        if (uri != null) sharedMedia.value = uri
    }
}

@Composable
private fun Root(activity: MainActivity) {
    val nav = rememberNavController()
    val start = if (activity.app().api == null) "login" else "people"
    NavHost(navController = nav, startDestination = start) {
        composable("login") {
            LoginScreen(onLoggedIn = { nav.navigate("people") { popUpTo("login") { inclusive = true } } })
        }
        composable("people") {
            PeopleScreen(
                sharedMedia = activity.sharedMedia.value,
                onOpen = { id -> nav.navigate("person/$id") },
                onCosts = { nav.navigate("costs") },
                onLogout = {
                    activity.app().logout()
                    nav.navigate("login") { popUpTo("people") { inclusive = true } }
                },
            )
        }
        composable("person/{id}", arguments = listOf(navArgument("id") { type = NavType.StringType })) { entry ->
            val id = entry.arguments?.getString("id") ?: return@composable
            PersonScreen(
                personaId = id,
                sharedMedia = activity.sharedMedia.value,
                onSharedConsumed = { activity.sharedMedia.value = null },
                onBack = { nav.popBackStack() },
                onOpenConversation = { t, name ->
                    nav.navigate("convo/$id?mid=${t.id}&chat=${AUri.encode(t.chatId)}&ts=${t.ts}&name=${AUri.encode(name)}")
                },
            )
        }
        composable(
            "convo/{pid}?mid={mid}&chat={chat}&ts={ts}&name={name}",
            arguments = listOf(
                navArgument("pid") { type = NavType.StringType },
                navArgument("mid") { type = NavType.LongType; defaultValue = 0L },
                navArgument("chat") { type = NavType.StringType; defaultValue = "" },
                navArgument("ts") { type = NavType.LongType; defaultValue = 0L },
                navArgument("name") { type = NavType.StringType; defaultValue = "" },
            ),
        ) { e ->
            val a = e.arguments ?: return@composable
            ConversationScreen(
                personaId = a.getString("pid") ?: return@composable,
                name = a.getString("name") ?: "",
                target = ConvTarget(a.getLong("mid"), a.getString("chat") ?: "", a.getLong("ts")),
                onBack = { nav.popBackStack() },
            )
        }
        composable("costs") { CostsScreen(onBack = { nav.popBackStack() }) }
    }
}
