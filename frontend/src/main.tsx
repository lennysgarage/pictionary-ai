import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/dela-gothic-one/latin-400.css'
import '@fontsource-variable/instrument-sans'
import './index.css'
import { Join } from './Join'

// Guests on phone data never download the host's pages.
const Tv = lazy(() => import('./Tv'))
const Deck = lazy(() => import('./Deck'))

const path = location.pathname.replace(/^\/+|\/+$/g, '')

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense>{path === 'tv' ? <Tv /> : path === 'deck' ? <Deck /> : <Join linked={path.toUpperCase()} />}</Suspense>
  </StrictMode>,
)
