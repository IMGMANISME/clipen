import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './motion.css'
import App from './App.tsx'
import { noteUncaught, PageBroke } from './PageBroke'
import { Silence } from './Silence'
import { applyFavicon } from './brandTheme'
import { TipLayer } from './Tip'
import { startMotion } from './motion'

applyFavicon()

const root = document.getElementById('root')!
startMotion(root)
noteUncaught()
createRoot(root).render(
  <StrictMode>
    <PageBroke><App /></PageBroke>
    <TipLayer />
    <Silence />
  </StrictMode>,
)
