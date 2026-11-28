import { Link } from 'react-router-dom'
import { Header, HeaderName, SkipToContent } from '@carbon/react'
import DesktopDownload from '../components/DesktopDownload'
import { repositoryUrl, releasesUrl } from '../config/project'

export default function HowItWorksPage() {
  return (
    <>
      <Header aria-label="MyoControl">
        <SkipToContent href="#main-content" />
        <HeaderName as={Link} to="/experiments" prefix="">
          MyoControl
        </HeaderName>
      </Header>
      <main id="main-content" className="guide-page">
        <Link className="text-link" to="/experiments">
          Open workspace
        </Link>
        <h1>How it works</h1>
        <p className="guide-intro">
          Record muscle signals, recognise hand gestures and explore your research.
        </p>
        <ol className="guide-steps">
          <li>
            <h2>Download the desktop app</h2>
            <p>
              Choose Windows x64, macOS Apple Silicon or macOS Intel. Python is included; no Docker
              setup is needed. Linux builds are not available yet.
            </p>
            <DesktopDownload />
          </li>
          <li>
            <h2>Record or replay</h2>
            <p>
              Pair your BITalino in Bluetooth settings and select it in Acquisition. Start with the
              bundled demo if you do not have a sensor.
            </p>
          </li>
          <li>
            <h2>Train and recognise</h2>
            <p>
              Prepare the demo dataset or collect labelled calibration and separate test
              repetitions. Compare LDA, SVM and MLP, inspect saved metrics and use a compatible
              model for capture or replay.
            </p>
          </li>
          <li>
            <h2>Keep your research together</h2>
            <p>
              Sign in under Cloud sync using this website’s API URL and your operator account, then
              select Sync on a recording or Sync research to workspace on a completed experiment.
              Open uploaded recordings, experiment history, models and evaluation results here.
            </p>
          </li>
        </ol>
        <footer className="guide-links">
          <a className="text-link" href={repositoryUrl} target="_blank" rel="noreferrer">
            GitHub
          </a>
          <a className="text-link" href={releasesUrl} target="_blank" rel="noreferrer">
            Releases and installation notes
          </a>
        </footer>
      </main>
    </>
  )
}
