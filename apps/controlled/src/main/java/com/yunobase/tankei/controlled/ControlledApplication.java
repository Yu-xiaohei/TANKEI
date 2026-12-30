package com.yunobase.tankei.controlled;

import android.app.Application;

import java.io.File;

public class ControlledApplication extends Application {
    private static volatile LocalStop localStop;

    @Override public void onCreate() {
        super.onCreate();
        localStop = createStop(getNoBackupFilesDir());
    }

    LocalStop createStop(File directory) {
        File marker = directory == null ? null : new File(directory, "local-stop-v1");
        return new LocalStop(marker, () -> false);
    }

    LocalStopActivity.Panel pairing(LocalStopActivity screen) {
        return null;
    }

    static LocalStop localStop() {
        if (localStop == null) throw new IllegalStateException("local reporting blocked");
        return localStop;
    }
}
