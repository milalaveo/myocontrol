# Guided model workflow

The app opens in **Control → Live recognition**. **Train a model** contains both personal training paths; research tools are grouped separately in navigation. The first screen offers three paths:

| Path                           | Data used for training                                | Next action                                       |
| ------------------------------ | ----------------------------------------------------- | ------------------------------------------------- |
| Use a ready-made model         | Existing DB2 training; no personal training           | Select a ready-made model in the picker           |
| Train on my recordings         | Personal calibration only, using LDA; no source model | Record a guided session or select a saved dataset |
| Personalise a ready-made model | Source model plus personal calibration                | Select a compatible source and a target dataset   |

The same saved calibration/test dataset can be reused for the two training paths. Test recordings remain separate. Other algorithm choices and detailed comparisons remain available in Experiments.

After training, the app saves the model and test result automatically. **Use in live recognition** selects that model and opens the live screen; it does not start the sensor. Models also remain available under **Choose model → Saved models**, labelled by training approach. The live toolbar displays the active model name and approach.

## Screen behaviour

- The next-step message reflects runtime startup, missing device/participant, missing model, missing rest reference, running capture/recognition, stopping and errors.
- The model and start/stop controls remain in a sticky toolbar on wider screens. Small screens use normal document flow to avoid covering the workspace.
- Four physical channels and the hand occupy adjacent columns on wide screens and stack on narrower screens. The rest form is outside that grid.
- Only models that require rest show the rest setup on the live screen. Start is unavailable until a reference has been bound. Binding and clearing rest publish updated runtime state immediately.
- In personalisation, selecting Relative RMS or Two-stage LDA shows **Record separate rest before personalisation**, including when using a saved dataset. The participant comes from the chosen dataset. Select the sensor, enter the electrode setup ID, choose the hand and press **Record 10 s of rest**. The completed recording is selected automatically; **Use this rest recording** explicitly validates and activates it. Personalisation remains disabled until a matching reference is active.
- Navigating between screens preserves an active reference. Changing the participant/device invalidates a mismatched reference; changing setup, hand or selected rest requires confirmation again. A new rest capture clears the old reference. Restarting the runtime still requires explicit confirmation; saved rest is never silently activated.
- The hand uses a neutral pose with an explicit **No live prediction** or **Waiting for fresh data** label when recognition is inactive or predictions are more than two seconds old. It does not silently retain a stale predicted gesture.
- Help buttons provide keyboard-accessible tooltips. Model selection remains in a modal; training-path alternatives and secondary settings are collapsible.
- **View experiment**, **View model** and **View result** open a large overlay with its own scrolling and a persistent header. Close with the cross or Escape to return to the same list position and focused button. Opening a recording from the frozen dataset temporarily replaces the details overlay; closing the recording returns to the selected experiment.

## Validation

`e2e/friendly-workflow.spec.ts` exercises target-only training through the UI without a source model, checks the saved lineage, opens the result in live recognition, verifies its visible identity and picker entry, keyboard tooltip access, side-by-side layout and narrow-screen overflow. Existing acquisition tests cover the corresponding personalisation flow and draft preservation. These are isolated-profile software tests, not physical-device accuracy tests.

Verified locally on 2026-12-25: 102 runtime tests passed (`.deps/ux-runtime-tests.log`); all 12 desktop scenarios passed (`.deps/ux-e2e-final.log`). After the final navigation and layout adjustments, five scenarios passed in the rebuilt executable, including both training paths and stale-prediction handling (`.deps/ux-packaged-tests.log`). The empty-catalog scenario is intentionally skipped in packaged mode and passed in the desktop suite. TypeScript/Vite, PyInstaller and local Electron packaging completed without publishing.

# Check saved models in a new session

Open **Experiments → Test models in a new session**. Select one or more saved models,
enter the participant and experiment prefix, and select the sensor. For gated models,
record and confirm a separate rest reference from the current electrode setup.
Continue to test recording and follow the ten prompts (two six-second repetitions
per gesture). Review each recording before accepting it. No calibration trials are
collected and no model is trained.

Choose **Use this test session**, then **Evaluate selected models**. Each model gets
an experiment named with the prefix and model name, using the same test recordings.
Completed evaluations remain saved if a later evaluation fails; retry skips the
models already completed in this window. Model weights stay unchanged. Document
whether electrodes were reapplied: a new recording alone does not demonstrate
robustness to a new electrode placement.
