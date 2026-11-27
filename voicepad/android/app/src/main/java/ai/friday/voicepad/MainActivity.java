package ai.friday.voicepad;

import android.Manifest;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.webkit.WebViewAssetLoader;

import org.json.JSONObject;

import java.util.ArrayList;

/** Hosts the VoicePad web app and gives it native speech recognition (WebView has none). */
public class MainActivity extends Activity {
    private WebView web;
    private SpeechRecognizer recognizer;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
        }
        // Serve assets from an https origin so the page is a secure context (clipboard, fetch CORS).
        WebViewAssetLoader loader = new WebViewAssetLoader.Builder()
                .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this)).build();
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                return loader.shouldInterceptRequest(r.getUrl());
            }
        });
        web.addJavascriptInterface(new Bridge(), "Native");
        setContentView(web);
        web.loadUrl("https://appassets.androidplatform.net/assets/index.html");
    }

    private void js(String code) { web.post(() -> web.evaluateJavascript(code, null)); }

    private class Bridge {
        @JavascriptInterface
        public void start(String lang) {
            runOnUiThread(() -> {
                if (recognizer == null) {
                    if (!SpeechRecognizer.isRecognitionAvailable(MainActivity.this)) {
                        js("__speechError('no speech service on this device');__speechEnd()");
                        return;
                    }
                    recognizer = SpeechRecognizer.createSpeechRecognizer(MainActivity.this);
                    recognizer.setRecognitionListener(new Listener());
                }
                Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                i.putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang);
                i.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true);
                recognizer.startListening(i);
            });
        }

        @JavascriptInterface
        public void stop() { runOnUiThread(() -> { if (recognizer != null) recognizer.stopListening(); }); }

        @JavascriptInterface
        public void copy(String text) {
            ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            cm.setPrimaryClip(ClipData.newPlainText("VoicePad", text));
        }

        @JavascriptInterface
        public void open(String url) {
            if (!url.startsWith("https://") && !url.startsWith("http://")) return;
            // An https link opens the matching app (Slack, Zoom, Gmail…) when it is installed.
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }
    }

    private class Listener implements RecognitionListener {
        private void send(Bundle b, boolean isFinal) {
            ArrayList<String> r = b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
            if (r != null && !r.isEmpty()) js("__speech(" + JSONObject.quote(r.get(0)) + "," + isFinal + ")");
        }
        @Override public void onResults(Bundle b) { send(b, true); js("__speechEnd()"); }
        @Override public void onPartialResults(Bundle b) { send(b, false); }
        @Override public void onError(int code) {
            String name = code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                    ? "no-speech"
                    : code == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ? "microphone permission denied" : "error " + code;
            js("__speechError(" + JSONObject.quote(name) + ");__speechEnd()");
        }
        @Override public void onReadyForSpeech(Bundle b) {}
        @Override public void onBeginningOfSpeech() {}
        @Override public void onRmsChanged(float v) {}
        @Override public void onBufferReceived(byte[] b) {}
        @Override public void onEndOfSpeech() {}
        @Override public void onEvent(int t, Bundle b) {}
    }

    @Override
    protected void onDestroy() {
        if (recognizer != null) recognizer.destroy();
        super.onDestroy();
    }
}
