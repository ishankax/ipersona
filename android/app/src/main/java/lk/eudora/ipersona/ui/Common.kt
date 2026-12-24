package lk.eudora.ipersona.ui

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import coil.compose.AsyncImage
import lk.eudora.ipersona.Api
import lk.eudora.ipersona.IPersonaApp
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

fun Context.app(): IPersonaApp = applicationContext as IPersonaApp

@Composable
fun rememberApi(): Api? = LocalContext.current.app().api

private val palette = listOf(0xFF1E5C4F, 0xFF6B4C9A, 0xFF9A4C6B, 0xFF4C6B9A, 0xFF9A7A4C, 0xFF4C9A86, 0xFF7A9A4C, 0xFFB0574F)

/** Profile photo, or the person's initials on a colour of their own. */
@Composable
fun Avatar(name: String, photoUrl: String, size: Dp = 48.dp, api: Api? = rememberApi()) {
    val initials = name.split(" ").filter { it.isNotBlank() }.take(2).joinToString("") { it.first().uppercase() }.ifEmpty { "?" }
    val color = Color(palette[(name.hashCode() and 0x7fffffff) % palette.size])
    Box(Modifier.size(size).clip(CircleShape).background(color), contentAlignment = Alignment.Center) {
        Text(initials, color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = (size.value * 0.38f).sp)
        if (photoUrl.isNotBlank() && api != null) {
            AsyncImage(model = api.abs(photoUrl), contentDescription = name, contentScale = ContentScale.Crop, modifier = Modifier.size(size).clip(CircleShape))
        }
    }
}

fun dayLabel(ts: Long): String {
    if (ts <= 0) return ""
    val c = Calendar.getInstance().apply { timeInMillis = ts * 1000 }
    val now = Calendar.getInstance()
    val sameYear = c.get(Calendar.YEAR) == now.get(Calendar.YEAR)
    val dayDiff = ((now.timeInMillis - c.timeInMillis) / 86_400_000L).toInt()
    return when {
        sameYear && c.get(Calendar.DAY_OF_YEAR) == now.get(Calendar.DAY_OF_YEAR) -> "Today"
        sameYear && dayDiff in 0..1 && now.get(Calendar.DAY_OF_YEAR) - c.get(Calendar.DAY_OF_YEAR) == 1 -> "Yesterday"
        sameYear -> SimpleDateFormat("EEE, d MMM", Locale.getDefault()).format(Date(ts * 1000))
        else -> SimpleDateFormat("d MMM yyyy", Locale.getDefault()).format(Date(ts * 1000))
    }
}

fun timeLabel(ts: Long): String = if (ts <= 0) "" else SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(ts * 1000))
fun dateLabel(ts: Long): String = if (ts <= 0) "—" else SimpleDateFormat("d MMM yyyy", Locale.getDefault()).format(Date(ts * 1000))
fun dateTimeLabel(ts: Long): String = if (ts <= 0) "" else SimpleDateFormat("d MMM yyyy, HH:mm", Locale.getDefault()).format(Date(ts * 1000))

fun shortAgo(ts: Long): String {
    if (ts <= 0) return ""
    val now = System.currentTimeMillis() / 1000
    return when (val d = now - ts) {
        in 0..59 -> "now"
        in 60..3599 -> "${d / 60}m"
        in 3600..86_399 -> timeLabel(ts)
        in 86_400..604_799 -> SimpleDateFormat("EEE", Locale.getDefault()).format(Date(ts * 1000))
        else -> SimpleDateFormat("d/M/yy", Locale.getDefault()).format(Date(ts * 1000))
    }
}

fun usd(v: Double): String = if (v < 0.01) "$" + String.format(Locale.US, "%.4f", v) else "$" + String.format(Locale.US, "%.2f", v)

/** Hands a file to another app (WhatsApp, Drive, Files…) through the system share sheet. */
fun Context.shareFile(file: File, mime: String) {
    val uri = FileProvider.getUriForFile(this, "$packageName.files", file)
    val send = Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    startActivity(Intent.createChooser(send, file.name))
}

fun Context.openFile(file: File, mime: String) {
    val uri = FileProvider.getUriForFile(this, "$packageName.files", file)
    startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
}

@Composable
fun Hint(text: String, modifier: Modifier = Modifier) {
    Text(text, modifier = modifier, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}
