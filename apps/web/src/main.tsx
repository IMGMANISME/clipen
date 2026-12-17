import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { applyFavicon } from './brand'
import { TipLayer } from './Tip'

applyFavicon()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
    <TipLayer />
  </StrictMode>,
)
