package com.yunobase.tankei.controlled;

import android.app.Application;

import java.io.File;

public final class ControlledApplication extends Application {
    private static volatile LocalStop localStop;

    @Override public void onCreate() {
        super.onCreate();
        File directory = getNoBackupFilesDir();
        File marker = directory == null ? null : new File(directory, "local-stop-v1");
        // There is no enrolled identity or authorization source in this offline build.
        localStop = new LocalStop(marker, () -> false);
    }

    static LocalStop localStop() {
        if (localStop == null) throw new IllegalStateException("local reporting blocked");
        return localStop;
    }
}
