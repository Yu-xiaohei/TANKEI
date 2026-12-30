package com.yunobase.tankei.controlled;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class LabApplication extends ControlledApplication {
    record Connection(DeviceBinding slot, DeviceBinding.StopEndpoint receipt) {}

    private final ExecutorService pairingWorker = Executors.newSingleThreadExecutor();

    // The pairing payload and launch intent cannot configure a trusted endpoint.
    Connection connection() { return null; }

    @Override LocalStopActivity.Panel pairing(LocalStopActivity screen) {
        return new PairingPanel(screen, connection(), pairingWorker);
    }
}
