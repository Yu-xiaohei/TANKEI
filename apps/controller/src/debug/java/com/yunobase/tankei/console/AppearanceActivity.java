package com.yunobase.tankei.console;

import android.app.Activity;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;

import java.io.IOException;
import java.util.Map;

public final class AppearanceActivity extends Activity {
    static final String NIGHT = "night";
    static final String PAIRING = "pairing";
    private static final String HOST = "appassets.androidplatform.net";
    private static final String PAGE = "/apps/web/alpha/theme.html";
    private static final String PAIRING_PAGE = "/apps/web/alpha/pairing.html";
    private static final Map<String, String> FILES = Map.ofEntries(
            Map.entry(PAGE, "text/html"),
            Map.entry(PAIRING_PAGE, "text/html"),
            Map.entry("/apps/web/alpha/preview.css", "text/css"),
            Map.entry("/apps/web/alpha/preview.js", "text/javascript"),
            Map.entry("/apps/web/alpha/pairing.css", "text/css"),
            Map.entry("/apps/web/alpha/pairing.js", "text/javascript"),
            Map.entry("/apps/web/device-summary.js", "text/javascript"),
            Map.entry("/apps/web/theme.css", "text/css"),
            Map.entry("/packages/design/components.css", "text/css"),
            Map.entry("/assets/brand/05-node/tankei-node-light-512.png", "image/png"),
            Map.entry("/assets/brand/05-node/tankei-node-dark-512.png", "image/png"),
            Map.entry("/assets/brand/03-web/tankei-web-auto-theme.svg", "image/svg+xml"));
    private WebView browser;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout frame = new FrameLayout(this);
        frame.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsets.CONSUMED;
        });
        setContentView(frame);
        if (WebView.getCurrentWebViewPackage() == null) {
            showError(frame);
            return;
        }
        browser = new WebView(this);
        browser.setId(R.id.preview_browser);
        browser.setVisibility(View.INVISIBLE);
        frame.addView(browser);
        ProgressBar loading = new ProgressBar(this);
        frame.addView(loading, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        WebSettings settings = browser.getSettings();
        settings.setAllowContentAccess(false);
        settings.setAllowFileAccess(false);
        settings.setBlockNetworkLoads(true);
        settings.setJavaScriptEnabled(true);
        browser.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onReceivedTitle(WebView view, String title) {
                boolean dark = title.endsWith("深色");
                int bars = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                getWindow().getInsetsController().setSystemBarsAppearance(dark ? 0 : bars, bars);
                frame.setBackgroundColor(dark ? 0xff2c2c2c : 0xfff5f5f5);
            }
        });
        browser.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                view.evaluateJavascript("window.__ready === true", result -> {
                    if (isDestroyed() || isFinishing()) return;
                    if ("true".equals(result)) {
                        frame.removeView(loading);
                        view.setVisibility(View.VISIBLE);
                    } else {
                        showError(frame);
                    }
                });
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                // A private document origin keeps History API navigation working without file access.
                Uri uri = request.getUrl();
                String path = uri.getEncodedPath();
                if ("https".equals(uri.getScheme()) && HOST.equals(uri.getAuthority())
                        && path != null && FILES.containsKey(path)) {
                    try {
                        return new WebResourceResponse(FILES.get(path), path.endsWith(".png") ? null : "UTF-8",
                                getAssets().open(path.substring(1)));
                    } catch (IOException ignored) {
                        // Never fall through to the network for a missing asset.
                    }
                }
                return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", Map.of(), null);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) showError(frame);
            }
        });
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT, () -> {
                    if (browser.canGoBack()) browser.goBack();
                    else finish();
                });
        String theme = switch (getIntent().getIntExtra(NIGHT, Configuration.UI_MODE_NIGHT_UNDEFINED)) {
            case Configuration.UI_MODE_NIGHT_YES -> "dark";
            case Configuration.UI_MODE_NIGHT_NO -> "light";
            default -> "system";
        };
        String page = getIntent().getBooleanExtra(PAIRING, false) ? PAIRING_PAGE : PAGE;
        browser.loadUrl("https://" + HOST + page + "?mode=app&handset=1&theme=" + theme);
    }

    private void showError(FrameLayout frame) {
        frame.removeAllViews();
        TextView error = new TextView(this);
        Typography.BODY.applyTo(error);
        error.setText(R.string.appearance_error);
        int gap = getResources().getDimensionPixelSize(R.dimen.tk_space_lg);
        error.setPadding(gap, gap, gap, gap);
        frame.addView(error);
    }

    @Override
    protected void onDestroy() {
        if (browser != null) {
            if (browser.getParent() instanceof FrameLayout frame) frame.removeView(browser);
            browser.destroy();
        }
        super.onDestroy();
    }
}
