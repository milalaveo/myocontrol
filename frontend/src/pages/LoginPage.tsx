import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import {
  Header,
  HeaderName,
  InlineNotification,
  Layer,
  SkipToContent,
  Stack,
  Tile,
} from '@carbon/react'
import LoginForm from '../components/LoginForm'
import { useAuth } from '../context/AuthContext'
import type { Credentials } from '../types/cloud'

export default function LoginPage() {
  const { session, notice, signIn } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const from = (location.state as { from?: string } | null)?.from
  const destination =
    from && /^\/(recordings|experiments|models|results|datasets)(\/|\?|$)/.test(from)
      ? from
      : '/experiments'

  if (session) return <Navigate to={destination} replace />

  async function submit(credentials: Credentials) {
    await signIn(credentials)
    navigate(destination, { replace: true })
  }

  return (
    <>
      <Header aria-label="MyoControl">
        <SkipToContent href="#main-content" />
        <HeaderName href="/login" prefix="">
          MyoControl
        </HeaderName>
      </Header>
      <main id="main-content" className="login-page">
        <section className="login-intro">
          <figure className="login-photo">
            <img
              src="/images/emg-login.jpg"
              alt="A participant wearing surface EMG electrodes on his arm while controlling a drone in an MIT research laboratory."
              width="900"
              height="600"
            />
            <figcaption>
              <a
                href="https://news.mit.edu/2020/conduct-a-bot-muscle-signals-can-pilot-robot-mit-csail-0427"
                target="_blank"
                rel="noreferrer"
              >
                Photo courtesy of the researchers / MIT
              </a>{' '}
              ·{' '}
              <a href="https://news.mit.edu/terms-of-use" target="_blank" rel="noreferrer">
                Image credit
              </a>
            </figcaption>
          </figure>
          <div className="login-intro__copy">
            <h1>MyoControl</h1>
            <p>A research system for EMG gesture recognition and simulated hand control.</p>
          </div>
        </section>
        <Tile className="login-panel">
          <Layer>
            <Stack gap={7}>
              <div>
                <h2>Welcome to MyoControl</h2>
                <p className="supporting-text">Use your MyoControl operator account.</p>
              </div>
              {notice && (
                <InlineNotification
                  kind="info"
                  title="Sign in required"
                  subtitle={notice}
                  hideCloseButton
                  lowContrast
                />
              )}
              <LoginForm onSubmit={submit} />
              <div className="login-panel__help">
                <span>New to the system?</span>
                <Link className="text-link" to="/how-it-works">
                  How it works?
                </Link>
              </div>
            </Stack>
          </Layer>
        </Tile>
      </main>
    </>
  )
}
