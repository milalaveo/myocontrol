import HelpTip from './HelpTip'

export type LearningPath = 'target_only' | 'personalised'

export default function ModelPaths({
  onReady,
  onLearn,
  selected,
  disabled = false,
}: {
  onReady: () => void
  onLearn: (path: LearningPath) => void
  selected?: LearningPath
  disabled?: boolean
}) {
  return (
    <section className="model-paths" aria-label="Ways to use a model">
      <div className="workflow-section-title">
        <h2>Choose your starting point</h2>
        <HelpTip label="Help with model choices">
          Ready-made models work without personal training. Target-only learns from your calibration
          recordings. Personalisation adapts a ready-made model. Test recordings are kept separate
          in both training paths.
        </HelpTip>
      </div>
      <div className="model-paths__grid">
        <button type="button" disabled={disabled} onClick={onReady} className="model-path-card">
          <span className="model-path-card__eyebrow">START WITHOUT TRAINING</span>
          <strong>Use a ready-made model</strong>
          <span>
            Choose a DB2 model and try recognition. Some models need 10 seconds of rest first.
          </span>
        </button>
        <button
          type="button"
          disabled={disabled}
          aria-pressed={selected === 'target_only'}
          onClick={() => onLearn('target_only')}
          className="model-path-card"
        >
          <span className="model-path-card__eyebrow">MY RECORDINGS ONLY</span>
          <strong>Train on my recordings</strong>
          <span>
            Build a model from your own calibration. No source model required (target-only).
          </span>
        </button>
        <button
          type="button"
          disabled={disabled}
          aria-pressed={selected === 'personalised'}
          onClick={() => onLearn('personalised')}
          className="model-path-card"
        >
          <span className="model-path-card__eyebrow">ADAPT AN EXISTING MODEL</span>
          <strong>Personalise a ready-made model</strong>
          <span>
            Use your calibration to adapt a source model, then check it on separate test recordings.
          </span>
        </button>
      </div>
    </section>
  )
}
