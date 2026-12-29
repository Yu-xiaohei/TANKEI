package com.yunobase.tankei.controlled;

import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.util.function.BooleanSupplier;

/** Process-wide stop for the controlled endpoint. No resume operation. */
final class LocalStop {
    enum State { NOT_REQUESTED, STOPPED, UNVERIFIED }

    private final File marker;
    private final BooleanSupplier authorized;
    private State state;
    private long streamEpoch;

    LocalStop(File marker, BooleanSupplier authorized) {
        this.marker = marker;
        this.authorized = authorized;
        state = readState();
    }

    synchronized State state() {
        return state;
    }

    synchronized void requireReporting() {
        if (state != State.NOT_REQUESTED || !authorized.getAsBoolean()) {
            throw new IllegalStateException("local reporting blocked");
        }
    }

    synchronized long streamEpoch() {
        return streamEpoch;
    }

    synchronized void invalidateStreams() {
        streamEpoch++;
    }

    synchronized void requireReporting(long epoch) {
        if (epoch != streamEpoch) throw new IllegalStateException("local reporting blocked");
        requireReporting();
    }

    synchronized State stop() {
        if (state == State.STOPPED) return state;
        // Deny even if storage is full or the directory is unavailable.
        state = State.UNVERIFIED;
        if (marker == null) return state;
        try {
            if (!marker.createNewFile() && readState() != State.STOPPED) return state;
            sync(marker);
            sync(marker.getParentFile());
            if (readState() == State.STOPPED) state = State.STOPPED;
        } catch (IOException | ErrnoException | SecurityException ignored) {
            // Keep blocking and expose the failed save to the local user.
        }
        return state;
    }

    private State readState() {
        try {
            if (marker == null || !marker.getParentFile().isDirectory()) return State.UNVERIFIED;
            if (Files.notExists(marker.toPath(), LinkOption.NOFOLLOW_LINKS)) {
                return State.NOT_REQUESTED;
            }
            if (Files.isRegularFile(marker.toPath(), LinkOption.NOFOLLOW_LINKS)
                    && Files.size(marker.toPath()) == 0) return State.STOPPED;
        } catch (IOException | SecurityException ignored) {
            // Only a verified absence is safe to treat as not requested.
        }
        return State.UNVERIFIED;
    }

    private static void sync(File file) throws ErrnoException {
        FileDescriptor descriptor = Os.open(file.getPath(),
                OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW, 0);
        try {
            Os.fsync(descriptor);
        } finally {
            Os.close(descriptor);
        }
    }
}
