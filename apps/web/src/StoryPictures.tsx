import type { ReactNode } from 'react'

/**
 * The pictures of the built-in templates: each beat of the story acted out in one drawn frame.
 *
 * They show what kind of film it is and in which order it tells its story, never what the film will look like,
 * so there are no title cards, no effects and no lettering in them. Only this page uses them; the AI never reads them.
 * The same person walks through all of them, in the terracotta top.
 */
const C = {
  skin: '#D9A987', skin2: '#B98262', hair: '#2B2522', grey: '#B9B1A6', me: '#C06C4A', blue: '#6E95BF', green: '#6B9A78', plum: '#8B749E',
  dark: '#2B2724', night: '#1E2836', dusk: '#3B4A5E', sky: '#A9C0C6', haze: '#CBD5D0', sunset: '#D9996B', sun: '#F1D9A0', sea: '#3F6F7F', sea2: '#578795',
  sand: '#CDB58E', stone: '#7D7870', path: '#A79C8B', wood: '#8C6347', wood2: '#6F4C36', wall: '#D8CDBB', paper: '#F0E9DD', leaf: '#5F7F5E', leaf2: '#46634C', lamp: '#EBC27A', red: '#A9493A',
}

type Point = [number, number]
type Look = { top?: string; hair?: string; skin?: string; pants?: string }

/** Someone seen whole: feet at x, y, h tall. Hands are places measured from the feet, on a 40-tall figure. */
function Someone({ x, y, h, hands = [[-8, -13], [8, -13]], step = 0, sit = false, back = false, bag, top = C.me, hair = C.hair, skin = C.skin, pants = C.dark, flip = false }:
  Look & { x: number; y: number; h: number; hands?: Point[]; step?: number; sit?: boolean; back?: boolean; bag?: string; flip?: boolean }) {
  const k = h / 40
  return <g transform={`translate(${x} ${y}) scale(${flip ? -k : k} ${k})`} strokeLinecap="round" strokeLinejoin="round" fill="none">
    {sit ? <path d="M-2-14h10v13" stroke={pants} strokeWidth="5.5" /> : <path d={`M-2.6-14L${-2.6 - step}-1M2.6-14L${2.6 + step}-1`} stroke={pants} strokeWidth="4.6" />}
    {bag && back === false && <rect x="-10" y="-28" width="8" height="14" rx="3" fill={bag} />}
    <rect x="-6" y="-29" width="12" height="17" rx="4.5" fill={top} />
    {back && bag && <rect x="-6.5" y="-28" width="13" height="14" rx="3.5" fill={bag} />}
    {hands.map(([a, b], n) => <g key={n}><path d={`M${n ? 4.6 : -4.6}-26L${a} ${b}`} stroke={top} strokeWidth="3.6" /><circle cx={a} cy={b} r="2.1" fill={skin} /></g>)}
    <circle cx="0" cy="-34.5" r="5.6" fill={skin} />
    {back ? <circle cx="0" cy="-35" r="6" fill={hair} /> : <path d="M-6-33.500A6 6 0 0 1 6-34.500Q3-37-1-37.500Q-4-37-6-33.500Z" fill={hair} />}
  </g>
}

/** Someone close to the camera: the middle of the face at x, y. */
function Close({ x, y, r, eyes = 'open', mouth = 'smile', top = C.me, hair = C.hair, skin = C.skin, long = false }:
  Look & { x: number; y: number; r: number; eyes?: 'open' | 'shut' | 'wide'; mouth?: 'smile' | 'open' | 'flat' | 'chew'; long?: boolean }) {
  const k = r / 20
  return <g transform={`translate(${x} ${y}) scale(${k})`} strokeLinecap="round" fill="none">
    {long && <path d="M-22 22V-4A22 22 0 0 1 22-4V22Z" fill={hair} />}
    <path d="M-38 62Q-36 27 0 27T38 62Z" fill={top} /><rect x="-7" y="12" width="14" height="19" rx="6" fill={skin} />
    <circle r="20" fill={skin} />
    <path d="M-21 2A21 21 0 0 1 21 0Q14-9 2-11Q-12-11-21 2Z" fill={hair} />
    {eyes === 'shut' ? <path d="M-11 1q3.500 3 7 0M4 1q3.500 3 7 0" stroke={C.dark} strokeWidth="1.800" /> : <><circle cx="-7.500" cy="1" r={eyes === 'wide' ? 2.800 : 2} fill={C.dark} /><circle cx="7.500" cy="1" r={eyes === 'wide' ? 2.800 : 2} fill={C.dark} /></>}
    {mouth === 'smile' ? <path d="M-6 9q6 6 12 0" stroke={C.dark} strokeWidth="1.800" /> : mouth === 'open' ? <path d="M-5.500 8h11q-1 8-5.500 8T-5.500 8Z" fill={C.red} />
      : mouth === 'chew' ? <path d="M-3 11q3-2 7 0" stroke={C.dark} strokeWidth="1.800" /> : <path d="M-4 11h8" stroke={C.dark} strokeWidth="1.800" />}
  </g>
}

/** Words being said, as lines: what is said comes from the footage. */
function Says({ x, y, w = 34, tail = -6 }: { x: number; y: number; w?: number; tail?: number }) {
  return <g><path d={`M${x} ${y}h${w}a4 4 0 0 1 4 4v12a4 4 0 0 1-4 4H${x + w / 2 + 4}l${tail} 7v-7H${x}a4 4 0 0 1-4-4v-12a4 4 0 0 1 4-4Z`} fill={C.paper} />
    <path d={`M${x + 2} ${y + 7}h${w - 4}M${x + 2} ${y + 13}h${w * 0.55}`} stroke={C.stone} strokeWidth="2" strokeLinecap="round" /></g>
}
const Back = ({ c }: { c: string }) => <rect x="-1" y="-1" width="162" height="162" fill={c} />
const Steam = ({ x, y }: { x: number; y: number }) => <path d={`M${x} ${y}q-3-4 0-8t0-8M${x + 9} ${y}q-3-4 0-8t0-8`} stroke={C.paper} strokeWidth="1.800" strokeLinecap="round" fill="none" opacity=".75" />
const Lamps = ({ y }: { y: number }) => <g><path d={`M-2 ${y}Q40 ${y + 16} 80 ${y + 2}T162 ${y}`} stroke={C.dark} strokeWidth="1" fill="none" />{[8, 28, 48, 68, 92, 112, 132, 152].map((x, n) => <circle key={x} cx={x} cy={y + [5, 10, 10, 5, 1, -2, -3, -1][n] + 2} r="2.600" fill={C.lamp} />)}</g>
/** The song under the pictures: low, higher, highest, then dying away. */
const Song = ({ heights }: { heights: number[] }) => <g><rect x="-1" y="72" width="162" height="19" fill={C.dark} />{heights.map((h, n) => <rect key={n} x={4 + n * 7.800} y={81.500 - h / 2} width="4" height={h} rx="2" fill={C.sun} />)}</g>
const Cup = ({ x, y, k = 1, c = C.paper }: { x: number; y: number; k?: number; c?: string }) => <g transform={`translate(${x} ${y}) scale(${k})`}><path d="M14-15h5a5 5 0 0 1 0 10h-6" stroke={c} strokeWidth="3" fill="none" /><path d="M-15-20H15L11-1Q11 0 9 0H-9Q-11 0-11-1Z" fill={c} /></g>
const Coat = ({ x, y, k = 1 }: { x: number; y: number; k?: number }) => <g transform={`translate(${x} ${y}) scale(${k})`}><path d="M-9-26L-24-16-19 10-13 8-14 28H14L13 8 19 10 24-16 9-26Q0-18-9-26Z" fill={C.blue} /><path d="M0-21V28M-10 14h6M4 14h6" stroke={C.night} strokeWidth="1.500" strokeLinecap="round" /></g>
const Rain = ({ lines }: { lines: Point[] }) => <path d={lines.map(([x, y]) => `M${x} ${y}l-3 9`).join('')} stroke={C.haze} strokeWidth="1.400" strokeLinecap="round" opacity=".8" />
const Phones = ({ x, y, k = 1, c = C.me }: { x: number; y: number; k?: number; c?: string }) => <g transform={`translate(${x} ${y}) scale(${k})`}><path d="M-18 6V0A18 18 0 0 1 18 0V6" stroke={C.dark} strokeWidth="4.500" fill="none" /><rect x="-24" y="0" width="12" height="20" rx="5.500" fill={c} /><rect x="12" y="0" width="12" height="20" rx="5.500" fill={c} /><rect x="-14" y="2" width="4" height="16" rx="2" fill={C.dark} /><rect x="10" y="2" width="4" height="16" rx="2" fill={C.dark} /></g>
const Cat = ({ x, y, k = 1, flip = false, children }: { x: number; y: number; k?: number; flip?: boolean; children?: ReactNode }) => <g transform={`translate(${x} ${y}) scale(${flip ? -k : k} ${k})`}>
  <path d="M10-4Q24-2 22-16" stroke={C.stone} strokeWidth="4" strokeLinecap="round" fill="none" /><path d="M-10 0Q-12-20 0-22T12 0Z" fill={C.stone} />
  <path d="M-12-36l2 0 5 6h9l5-6 2 0 1 14Q10-14 0-14T-12-22Z" fill={C.stone} /><circle cx="-4.500" cy="-24" r="1.600" fill={C.dark} /><circle cx="4.500" cy="-24" r="1.600" fill={C.dark} />{children}</g>
const Cake = ({ x, y }: { x: number; y: number }) => <g transform={`translate(${x} ${y})`}><rect x="-14" y="-12" width="28" height="12" rx="2" fill={C.sunset} /><path d="M-14-12q0-6 6-6h16q6 0 6 6v3q-4 4-7 0t-7 0-7 0-7 0Z" fill={C.paper} /><circle cx="0" cy="-20" r="3" fill={C.red} /></g>

/** One film's frames, in the order it tells its story. tall ones are upright films. */
type Story = { width: number; height: number; frames: ReactNode[] }
const wide = (...frames: ReactNode[]): Story => ({ width: 160, height: 90, frames })
const tall = (width: number, ...frames: ReactNode[]): Story => ({ width, height: 160, frames })

export const STORIES: Record<string, Story> = {
  // Where to, the way there, doing something there, saying how it was: filmed by the one who goes.
  'travel-vlog': wide(
    <><Back c={C.haze} /><path d="M96 0h64v90H96Z" fill={C.wall} /><rect x="110" y="12" width="36" height="78" fill={C.sky} /><path d="M110 62q14-14 36-6v34h-36Z" fill={C.leaf} /><circle cx="134" cy="28" r="7" fill={C.sun} />
      <rect x="126" y="66" width="24" height="26" rx="3" fill={C.blue} /><path d="M132 66v-9h12v9" stroke={C.dark} strokeWidth="2" fill="none" /><Close x={56} y={42} r={21} /><path d="M20 98Q8 70 0 62" stroke={C.me} strokeWidth="13" strokeLinecap="round" /></>,
    <><Back c={C.wood2} /><rect x="12" y="8" width="136" height="54" rx="7" fill={C.sky} /><path d="M12 44l26-18 22 16 24-22 34 26 30-12v21q0 7-7 7H19q-7 0-7-7Z" fill={C.leaf2} /><path d="M12 52h136v3q0 7-7 7H19q-7 0-7-7Z" fill={C.sand} />
      <path d="M80 8v54" stroke={C.wood2} strokeWidth="4" /><rect x="0" y="72" width="160" height="20" fill={C.green} /><Someone x={42} y={99} h={62} sit back={false} hands={[[-4, -15], [10, -21]]} /><rect x="55" y="60" width="6" height="10" rx="1.500" fill={C.dark} /></>,
    <><Back c={C.sky} /><path d="M0 52h160v40H0Z" fill={C.sea} /><path d="M0 60h30M60 58h40M120 64h40" stroke={C.sea2} strokeWidth="2" /><path d="M94 92l8-30h58v30Z" fill={C.path} /><path d="M118 62l5-46h14l5 46Z" fill={C.paper} /><path d="M120.500 42l1.300-12h16.400l1.300 12Z" fill={C.red} /><rect x="122" y="8" width="16" height="9" rx="1" fill={C.lamp} /><path d="M120 8l10-6 10 6Z" fill={C.red} />
      <path d="M0 76h96v16H0Z" fill={C.wood} /><Someone x={46} y={82} h={50} hands={[[-9, -14], [16, -27]]} step={1} bag={C.leaf2} /><path d="M66 48l30-24" stroke={C.dark} strokeWidth="1.500" /><path d="M96 24q4 26-2 40" stroke={C.paper} strokeWidth=".8" fill="none" /></>,
    <><Back c={C.sunset} /><circle cx="118" cy="40" r="15" fill={C.sun} /><path d="M0 56h160v36H0Z" fill={C.dusk} /><path d="M104 62h28M108 68h20" stroke={C.sun} strokeWidth="2" strokeLinecap="round" /><Close x={52} y={46} r={22} eyes="shut" /><Says x={88} y={12} w={42} tail={-12} /></>,
  ),
  // One song through the whole trip: it comes in, goes from place to place, opens up, and settles.
  'travel-highlight': wide(
    <><Back c={C.dusk} /><path d="M-1-1h162v73H-1Z" fill={C.dusk} /><path d="M50 6h60a22 22 0 0 1 22 22v16a22 22 0 0 1-22 22H50A22 22 0 0 1 28 44V28A22 22 0 0 1 50 6Z" fill={C.sky} /><path d="M29 48q12-10 24-3t22-3 24 4 32-3a22 22 0 0 1-21 23H50A22 22 0 0 1 29 48Z" fill={C.paper} /><path d="M74 50l56-14 4 6-46 16Z" fill={C.stone} /><Song heights={[2, 3, 2, 4, 3, 5, 3, 4, 6, 4, 5, 3, 5, 6, 5, 6, 5, 7, 6, 7]} /></>,
    <><Back c={C.dark} /><rect x="0" y="0" width="51" height="72" fill={C.sky} /><path d="M0 72V34h12V20h14v18h12V28h13v44Z" fill={C.stone} /><Someone x={26} y={73} h={26} back bag={C.leaf2} /><rect x="54" y="0" width="52" height="72" fill={C.haze} /><path d="M54 50q26-16 52 0v22H54Z" fill={C.leaf} /><path d="M66 72V34M94 72V34M60 32h40M64 42h32" stroke={C.red} strokeWidth="4.500" />
      <rect x="109" y="0" width="52" height="72" fill={C.wood} /><ellipse cx="134" cy="48" rx="22" ry="12" fill={C.paper} /><ellipse cx="134" cy="45" rx="16" ry="7.500" fill={C.sunset} /><path d="M124 43q6-4 11 0t10 0" stroke={C.sun} strokeWidth="2.500" fill="none" /><circle cx="140" cy="45" r="3.500" fill={C.leaf} /><Song heights={[5, 8, 6, 9, 7, 9, 6, 8, 10, 7, 9, 8, 10, 7, 9, 10, 8, 11, 9, 11]} /></>,
    <><Back c={C.sunset} /><circle cx="80" cy="46" r="24" fill={C.sun} /><path d="M0 48l30-22 24 18 18-10 26 16 28-26 34 26v22H0Z" fill={C.plum} /><path d="M0 60q40-12 80-2t80-4v18H0Z" fill={C.night} /><Someone x={70} y={62} h={26} back hands={[[-14, -36], [13, -36]]} /><Someone x={88} y={62} h={23} back top={C.blue} hands={[[-13, -36], [13, -34]]} /><Song heights={[8, 11, 9, 12, 11, 14, 12, 15, 14, 16, 15, 16, 14, 16, 15, 13, 15, 12, 14, 11]} /></>,
    <><Back c={C.dusk} /><circle cx="124" cy="18" r="7" fill={C.paper} /><path d="M0 44h160v30H0Z" fill={C.sea} /><path d="M112 50h24M116 56h16" stroke={C.haze} strokeWidth="1.500" strokeLinecap="round" /><path d="M0 60q60-8 160 4v10H0Z" fill={C.wood2} /><Someone x={52} y={66} h={30} back /><Someone x={66} y={66} h={27} back top={C.blue} /><Song heights={[9, 7, 8, 6, 7, 5, 6, 4, 5, 4, 3, 4, 3, 2, 3, 2, 2, 2, 2, 2]} /></>,
  ),
  // One line runs on from frame to frame while the place around it changes.
  'travel-vfx-reels': tall(58,
    <><Back c={C.haze} /><path d="M0 0h18v104H0ZM40 0h18v96H40Z" fill={C.stone} /><path d="M4 14h9M4 30h9M4 46h9M4 62h9M45 12h9M45 28h9M45 44h9M45 60h9" stroke={C.lamp} strokeWidth="6" /><path d="M0 104l58-8v64H0Z" fill={C.path} /><path d="M-2 132Q30 128 60 112" stroke={C.paper} strokeWidth="5" fill="none" /><Someone x={26} y={136} h={50} back step={3} bag={C.leaf2} /></>,
    <><Back c={C.sky} /><path d="M0 60l20-18 18 14 20-16v60H0Z" fill={C.leaf2} /><path d="M0 104l58-10v66H0Z" fill={C.sand} /><rect x="-4" y="66" width="52" height="36" rx="5" fill={C.green} transform="rotate(-9 24 84)" /><path d="M2 77h9M16 75h9M30 73h9" stroke={C.paper} strokeWidth="9" /><path d="M-2 112Q28 110 60 92" stroke={C.paper} strokeWidth="5" fill="none" /><Someone x={16} y={150} h={40} back step={2} bag={C.leaf2} /></>,
    <><Back c={C.sky} /><path d="M0 70h58v92H0Z" fill={C.sea} /><path d="M6 108h14M30 122h18M8 138h20" stroke={C.sea2} strokeWidth="2.500" strokeLinecap="round" /><path d="M-2 92Q28 84 60 62" stroke={C.dark} strokeWidth="9" fill="none" /><path d="M10 92v70M32 82v80M50 72v90" stroke={C.stone} strokeWidth="3.500" /><path d="M-2 92Q28 84 60 62" stroke={C.paper} strokeWidth="5" fill="none" /><Someone x={26} y={83} h={24} step={4} bag={C.leaf2} /></>,
    <><Back c={C.sunset} /><circle cx="36" cy="34" r="17" fill={C.sun} /><path d="M0 92l26-52 32 56v66H0Z" fill={C.plum} /><path d="M17 58l9-18 11 19-6 4-5-5-5 4Z" fill={C.paper} /><path d="M0 124q28-22 58-8v46H0Z" fill={C.night} /><path d="M-2 62Q60 70 40 92T8 116Q0 134 60 132" stroke={C.paper} strokeWidth="6" fill="none" /><Someone x={32} y={92} h={24} hands={[[-13, -34], [13, -34]]} bag={C.leaf2} /></>,
    <><Back c={C.haze} /><path d="M0 92h58v70H0Z" fill={C.sand} /><path d="M0 74h58v18H0Z" fill={C.sea2} /><path d="M-2 132Q20 132 34 128" stroke={C.paper} strokeWidth="5" strokeLinecap="round" fill="none" /><Someone x={36} y={132} h={32} back bag={C.leaf2} /></>,
  ),
  // A question, one place after another, trying it for real, and the answer in hand.
  'travel-program': wide(
    <><Back c={C.sky} /><path d="M0 66q50-14 160-2v28H0Z" fill={C.leaf} /><path d="M70 92Q84 74 74 66M96 92Q92 76 118 64" stroke={C.path} strokeWidth="8" fill="none" /><path d="M126 78V26" stroke={C.wood2} strokeWidth="4" /><path d="M104 28h34l7 6-7 6h-34ZM148 46h-32l-7 6 7 6h32Z" fill={C.paper} /><Someone x={46} y={86} h={58} hands={[[-8, -13], [7, -31]]} bag={C.leaf2} /><circle cx="60" cy="24" r="1.800" fill={C.paper} /><circle cx="66" cy="18" r="2.800" fill={C.paper} /><path d="M72 12q-2-9 8-9 8-4 12 3 8 1 5 8-3 6-10 4-10 3-15-6Z" fill={C.paper} /><path d="M80 9h10l-1.500 5h-7Z" fill={C.wood} /></>,
    <><Back c={C.wall} /><path d="M12 10l44 8 48-8 44 8v62l-44-8-48 8-44-8Z" fill={C.paper} /><path d="M56 18v62M104 10v62" stroke={C.wall} strokeWidth="2" /><path d="M12 56q28-6 44 6t48-4 44 6v16l-44-8-48 8-44-8Z" fill={C.sea2} /><path d="M30 48Q48 22 78 40T130 34" stroke={C.red} strokeWidth="2.500" strokeDasharray="6 5" fill="none" />{([[30, 48], [78, 40], [130, 34]] as Point[]).map(([x, y]) => <path key={x} d={`M${x} ${y}q-8-10-8-15a8 8 0 0 1 16 0q0 5-8 15Z`} fill={C.me} />)}{[30, 78, 130].map((x, n) => <circle key={x} cx={x} cy={[33, 25, 19][n]} r="3" fill={C.paper} />)}</>,
    <><Back c={C.wood2} /><path d="M0 12h160M0 32h52M110 32h50" stroke={C.wood} strokeWidth="3" /><path d="M10 30v-7h9v7M28 30V19h7v11M124 30v-9h11v9M142 30V20h7v10" fill={C.sand} /><rect x="0" y="80" width="160" height="12" fill={C.dark} /><path d="M66 90V72h28v18Z" fill={C.stone} /><ellipse cx="80" cy="71" rx="21" ry="4" fill={C.path} /><path d="M69 69q-5-14 3-20h17q7 6 1 20Z" fill={C.sunset} /><ellipse cx="80.500" cy="49" rx="8.500" ry="2.500" fill={C.wood2} />
      <Someone x={42} y={90} h={62} hands={[[14, -18], [15, -22]]} /><Someone x={122} y={90} h={60} hands={[[14, -18], [16, -23]]} top={C.leaf} hair={C.grey} skin={C.skin2} flip /></>,
    <><Back c={C.sand} /><path d="M100 0h44v52h-44Z" fill={C.haze} /><path d="M122 0v52M100 26h44" stroke={C.wood} strokeWidth="3" /><path d="M0 74h160v18H0Z" fill={C.wood} /><Close x={58} y={34} r={21} mouth="open" /><path d="M41 62h34q0 16-9 20H50q-9-4-9-20Z" fill={C.sunset} /><ellipse cx="58" cy="62" rx="17" ry="3.500" fill={C.wood2} transform="rotate(-5 58 62)" /><path d="M20 94Q22 80 38 74M96 94Q94 80 78 74" stroke={C.me} strokeWidth="12" strokeLinecap="round" fill="none" /><circle cx="41" cy="72" r="6" fill={C.skin} /><circle cx="75" cy="72" r="6" fill={C.skin} /></>,
  ),
  // Why this place, the dish arriving, the first bite, the verdict.
  'food-review': wide(
    <><Back c={C.dusk} /><rect x="54" y="8" width="96" height="76" fill={C.wood2} /><rect x="62" y="34" width="34" height="34" fill={C.lamp} /><path d="M79 34v34M62 51h34" stroke={C.wood2} strokeWidth="2.500" /><rect x="106" y="32" width="34" height="52" fill={C.lamp} /><path d="M106 32h34v17h-10v-3h-2v3h-10v-3h-2v3h-10Z" fill={C.red} /><path d="M50 14h104l6 14H44Z" fill={C.paper} /><path d="M62 14h12l-2 14H58ZM86 14h12v14H85ZM111 14h12l3 14h-14ZM136 14h12l7 14h-14Z" fill={C.me} /><path d="M0 84h160v8H0Z" fill={C.dark} /><Someone x={26} y={86} h={52} hands={[[-7, -13], [13, -28]]} step={2} top={C.me} /></>,
    <><Back c={C.wood} /><path d="M0 30h160M0 62h160" stroke={C.wood2} strokeWidth="1.500" /><ellipse cx="80" cy="56" rx="48" ry="25" fill={C.paper} /><ellipse cx="80" cy="52" rx="40" ry="18" fill={C.sunset} /><path d="M52 52q8-8 16 0t16 0 16 0M56 59q8-7 15 0t15 0 14 0" stroke={C.sun} strokeWidth="3.500" fill="none" strokeLinecap="round" /><ellipse cx="100" cy="46" rx="11" ry="6.500" fill={C.wood2} /><circle cx="66" cy="45" r="7.500" fill={C.paper} /><circle cx="66" cy="45" r="4" fill={C.lamp} /><path d="M80 41l7-4 3 5-7 3Z" fill={C.leaf} /><Steam x={74} y={28} /><path d="M-4 66Q10 52 30 56" stroke={C.skin} strokeWidth="11" strokeLinecap="round" fill="none" /><path d="M164 66q-14-14-34-10" stroke={C.skin} strokeWidth="11" strokeLinecap="round" fill="none" /></>,
    <><Back c={C.dusk} /><circle cx="22" cy="18" r="8" fill={C.lamp} /><circle cx="140" cy="14" r="6" fill={C.lamp} /><Close x={76} y={34} r={26} eyes="shut" mouth="open" /><path d="M74 50q-3 12 0 30M79 51q-1 13 2 29M84 52q-1 12 2 28" stroke={C.sun} strokeWidth="2.800" strokeLinecap="round" fill="none" /><path d="M146 66L70 58M146 60L70 55" stroke={C.wood} strokeWidth="2.500" strokeLinecap="round" /><path d="M132 92q0-22 18-26l12 2v24Z" fill={C.me} /><circle cx="142" cy="64" r="8" fill={C.skin} /><path d="M66 78h52q-3 14-14 14H80q-11 0-14-14Z" fill={C.paper} /></>,
    <><Back c={C.dusk} /><circle cx="22" cy="18" r="8" fill={C.lamp} /><path d="M0 76h160v16H0Z" fill={C.wood} /><Close x={52} y={42} r={21} /><path d="M108 66h38q-2 14-11 14h-16q-9 0-11-14Z" fill={C.paper} /><path d="M112 67q15 5 30 0" stroke={C.sunset} strokeWidth="2" fill="none" /><path d="M114 64l34-8M116 65l34-5" stroke={C.wood2} strokeWidth="2" strokeLinecap="round" /><Says x={88} y={12} w={44} tail={-14} /></>,
  ),
  // One thing is different today, a few small things, the one nobody saw coming, and the day winds down.
  'daily-vlog': wide(
    <><Back c={C.wall} /><rect x="58" y="8" width="66" height="56" fill={C.dusk} /><path d="M58 52q18-8 34-2t32-3v17H58Z" fill={C.paper} />{([[66, 18], [78, 30], [90, 16], [102, 34], [114, 20], [70, 42], [96, 44], [116, 40], [84, 22], [108, 12]] as Point[]).map(([x, y]) => <circle key={`${x}${y}`} cx={x} cy={y} r="2" fill={C.paper} />)}<path d="M91 8v56M58 36h66" stroke={C.paper} strokeWidth="3" /><path d="M46 4h16q2 34-8 64H46ZM136 4h-16q-2 34 8 64h8Z" fill={C.green} /><path d="M0 80h160v12H0Z" fill={C.wood} /><Someone x={84} y={88} h={56} back hands={[[-13, -30], [13, -30]]} /></>,
    <><Back c={C.dark} /><rect x="0" y="0" width="52" height="92" fill={C.sand} /><Cup x={24} y={62} k={1.100} /><Steam x={20} y={36} /><rect x="54" y="0" width="52" height="92" fill={C.sky} /><path d="M70 66h20l-3 20H73Z" fill={C.me} /><path d="M80 66V40M80 54q-14 0-16-14 14 0 16 14ZM80 46q12-2 14-16-13 2-14 16Z" stroke={C.leaf2} strokeWidth="2" fill={C.leaf} /><path d="M108 0h52v92h-52Z" fill={C.haze} /><path d="M108 22h52" stroke={C.dark} strokeWidth="1.500" /><path d="M114 22h14l5 6-4 4v18h-16V32l-4-4Z" fill={C.blue} /><path d="M140 22h12v14l-2 18h-4l0-14h-1l-1 14h-4Z" fill={C.plum} /></>,
    <><Back c={C.haze} /><path d="M0 0h160v26H0Z" fill={C.wall} /><path d="M116 32q-8-7 0-14t-2-14M134 32q8-7 0-14t4-14" stroke={C.path} strokeWidth="7" strokeLinecap="round" fill="none" /><rect x="104" y="30" width="44" height="42" rx="3" fill={C.stone} /><rect x="110" y="42" width="32" height="24" rx="2" fill={C.dark} /><path d="M112 36h4M122 36h4M132 36h4" stroke={C.dark} strokeWidth="3" strokeLinecap="round" /><path d="M0 72h160v20H0Z" fill={C.wood} /><Close x={46} y={40} r={20} eyes="wide" mouth="open" /><path d="M72 76h32l-2 6H74Z" fill={C.paper} /><path d="M76 76q2-10 12-9t13 9Z" fill={C.dark} /></>,
    <><Back c={C.night} /><path d="M128 78V34" stroke={C.stone} strokeWidth="2.500" /><path d="M116 34h24l-6-16h-12Z" fill={C.lamp} /><rect x="24" y="40" width="78" height="30" rx="8" fill={C.green} /><path d="M18 56h12v24H18ZM96 56h12v24H96Z" fill={C.leaf2} /><path d="M28 64h70v16H28Z" fill={C.green} /><path d="M0 80h160v12H0Z" fill={C.wood2} /><Someone x={52} y={82} h={46} sit hands={[[-4, -17], [12, -17]]} /><Cat x={80} y={66} k={0.620} /></>,
  ),
  // The best second first, how it came to that, the whole of it, and stop.
  'shorts-highlight': tall(72,
    <><Back c={C.plum} /><path d="M0 118h74v44H0Z" fill={C.wood} /><g transform="rotate(-24 30 60)"><Cat x={30} y={78} k={1.150} /><path d="M20 70l-9 14M40 70l8 14" stroke={C.stone} strokeWidth="6" strokeLinecap="round" /></g><Cake x={46} y={118} /><path d="M8 26l6 8M30 14l1 10M54 22l-5 8" stroke={C.paper} strokeWidth="2.500" strokeLinecap="round" /></>,
    <><Back c={C.haze} /><path d="M0 96h74v66H0Z" fill={C.wood} /><Cake x={48} y={96} /><Cat x={20} y={150} k={1.050} /><path d="M26 114l14-18" stroke={C.paper} strokeWidth="1.800" strokeDasharray="3 4" /></>,
    <><Back c={C.plum} /><path d="M0 118h74v44H0Z" fill={C.wood} /><path d="M36 54l7 18 17-10-6 19 18 4-17 9 12 16-20-4-1 19-13-15-14 14 1-20-19 3 14-15-14-12 19-1-3-19 14 12Z" fill={C.paper} /><Cat x={36} y={112} k={1.100}><path d="M-9-29q1-7 9-8t9 8q-2 5-5 1t-5 2-5-2-3-1Z" fill={C.sunset} /></Cat><circle cx="14" cy="50" r="3" fill={C.red} /><circle cx="62" cy="42" r="3.500" fill={C.sunset} stroke={C.paper} strokeWidth="2" /></>,
    <><Back c={C.dusk} /><path d="M0 118h74v44H0Z" fill={C.wood2} /><Cat x={36} y={122} k={1.350}><path d="M-3-20h6q0 5-3 5t-3-5Z" fill={C.paper} /><path d="M-9-29q1-7 9-8t9 8q-2 5-5 1t-5 2-5-2-3-1Z" fill={C.paper} /></Cat><ellipse cx="36" cy="126" rx="26" ry="4" fill={C.paper} /><circle cx="60" cy="134" r="2.500" fill={C.sunset} /><circle cx="14" cy="138" r="2" fill={C.sunset} /></>,
  ),
  // Whose day it is, people arriving, the moment, and the lights before everyone leaves.
  'event-recap': wide(
    <><Back c={C.green} /><path d="M0 58h160v34H0Z" fill={C.paper} /><rect x="84" y="24" width="48" height="50" rx="2" fill={C.paper} transform="rotate(6 108 49)" /><circle cx="101" cy="48" r="8" stroke={C.lamp} strokeWidth="2.800" fill="none" /><circle cx="111" cy="50" r="8" stroke={C.lamp} strokeWidth="2.800" fill="none" /><path d="M96 66l22 2.500" stroke={C.grey} strokeWidth="2.500" strokeLinecap="round" /><path d="M34 80L46 50 58 80Z" fill={C.haze} /><circle cx="36" cy="44" r="9" fill={C.me} /><circle cx="52" cy="42" r="10" fill={C.sunset} /><circle cx="44" cy="31" r="9" fill={C.paper} /><circle cx="58" cy="32" r="6" fill={C.plum} /><path d="M26 34q-6-6-3-13 7 4 3 13ZM66 46q9-2 12-9-9-1-12 9Z" fill={C.leaf2} /></>,
    <><Back c={C.sky} /><path d="M0 54q80-14 160 0v38H0Z" fill={C.leaf} /><path d="M52 92L70 50h20l18 42Z" fill={C.sand} /><path d="M58 54V24q0-16 22-16t22 16v30" stroke={C.paper} strokeWidth="5" fill="none" /><circle cx="60" cy="24" r="5" fill={C.me} /><circle cx="66" cy="13" r="5" fill={C.sunset} /><circle cx="95" cy="13" r="5" fill={C.plum} /><circle cx="101" cy="25" r="5" fill={C.me} /><Someone x={76} y={78} h={42} step={1} hands={[[-9, -14], [12, -33]]} top={C.blue} /><Someone x={94} y={82} h={42} top={C.plum} hair={C.grey} /><Someone x={26} y={86} h={48} back top={C.leaf2} hair={C.wood2} hands={[[-8, -13], [13, -33]]} /><Someone x={134} y={88} h={50} back top={C.dusk} /></>,
    <><Back c={C.haze} /><path d="M0 40q80-18 160 0v52H0Z" fill={C.leaf} /><circle cx="80" cy="34" r="28" stroke={C.paper} strokeWidth="5" fill="none" /><circle cx="54" cy="24" r="6" fill={C.me} /><circle cx="106" cy="24" r="6" fill={C.sunset} /><circle cx="80" cy="6" r="6" fill={C.plum} /><path d="M83 74l5-40h12l8 40Z" fill={C.paper} /><Someone x={66} y={74} h={50} top={C.night} hands={[[-8, -13], [11, -20]]} /><Someone x={94} y={74} h={47} top={C.paper} pants={C.paper} hair={C.wood2} hands={[[-12, -21], [8, -14]]} />
      {([[12, C.blue, C.hair], [36, C.plum, C.grey], [60, C.leaf2, C.hair], [100, C.me, C.wood2], [124, C.dusk, C.grey], [148, C.wood, C.hair]] as [number, string, string][]).map(([x, top, hair]) => <g key={x}><path d={`M${x - 13} 92q0-11 13-11t13 11Z`} fill={top} /><circle cx={x} cy="77" r="7.500" fill={hair} /></g>)}</>,
    <><Back c={C.dusk} /><Lamps y={10} /><path d="M0 74h160v18H0Z" fill={C.wood2} /><path d="M14 62h40v12H14Z" fill={C.haze} /><path d="M20 74v10M48 74v10" stroke={C.stone} strokeWidth="3" /><path d="M24 54h20v8H24ZM28 47h12v7H28Z" fill={C.paper} /><circle cx="34" cy="44" r="3" fill={C.me} /><Someone x={76} y={84} h={48} top={C.blue} pants={C.night} hands={[[-12, -31], [10, -24]]} /><Someone x={94} y={84} h={45} top={C.paper} pants={C.paper} hair={C.wood2} hands={[[-9, -25], [12, -31]]} /><Someone x={126} y={86} h={46} top={C.me} hair={C.wood2} pants={C.night} hands={[[-12, -34], [8, -13]]} /><Someone x={146} y={86} h={42} top={C.leaf} pants={C.night} hands={[[-8, -13], [9, -34]]} /></>,
  ),
  // The box, what comes out of it, the thing itself, and the first time using it.
  'product-unboxing': wide(
    <><Back c={C.green} /><path d="M0 66h160v26H0Z" fill={C.wood} /><path d="M48 30h64v46H48Z" fill={C.sand} /><path d="M48 30l8-10h48l8 10Z" fill={C.path} /><path d="M74 20h12v24H74Z" fill={C.paper} /><path d="M-4 84Q24 78 46 62M164 84q-28-6-50-22" stroke={C.me} strokeWidth="13" strokeLinecap="round" fill="none" /><circle cx="48" cy="60" r="7" fill={C.skin} /><circle cx="112" cy="60" r="7" fill={C.skin} /></>,
    <><Back c={C.wood} /><path d="M10 18h54v54H10Z" fill={C.sand} /><path d="M16 24h42v42H16Z" fill={C.path} /><Phones x={37} y={38} k={0.720} c={C.path} /><path d="M80 20q14-8 20 2t18 2" stroke={C.dark} strokeWidth="3.500" fill="none" strokeLinecap="round" /><rect x="116" y="19" width="10" height="8" rx="2" fill={C.stone} /><rect x="80" y="42" width="26" height="32" rx="2" fill={C.paper} /><path d="M85 50h16M85 56h16M85 62h9" stroke={C.stone} strokeWidth="2" /><ellipse cx="132" cy="56" rx="18" ry="16" fill={C.dusk} /><path d="M116 52q16 8 32 0" stroke={C.stone} strokeWidth="2" fill="none" /></>,
    <><Back c={C.haze} /><path d="M0 70h160v22H0Z" fill={C.wall} /><ellipse cx="80" cy="76" rx="42" ry="5" fill={C.path} /><Phones x={80} y={36} k={1.850} /></>,
    <><Back c={C.sunset} /><path d="M112 6h38v44h-38Z" fill={C.haze} /><path d="M131 6v44" stroke={C.wood2} strokeWidth="3" /><path d="M112 40q18-10 38 0v10h-38Z" fill={C.leaf} /><Close x={70} y={44} r={25} eyes="shut" top={C.dusk} /><path d="M42 44V38a28 28 0 0 1 56 0v6" stroke={C.dark} strokeWidth="6" fill="none" /><rect x="35" y="36" width="13" height="24" rx="6" fill={C.me} /><rect x="92" y="36" width="13" height="24" rx="6" fill={C.me} /></>,
  ),
  // The doubt, using it for real, looking at the proof, and who it suits.
  'product-review': wide(
    <><Back c={C.wall} /><path d="M52 12h100" stroke={C.wood2} strokeWidth="3.500" /><path d="M104 12v8" stroke={C.wood2} strokeWidth="2" /><Coat x={104} y={48} /><Someone x={34} y={92} h={66} hands={[[-7, -13], [4, -28]]} back={false} top={C.me} /><path d="M56 21q1-8 8-8t8 7q0 5-5 7-3 1.500-3 5" stroke={C.dark} strokeWidth="3.500" strokeLinecap="round" fill="none" /><circle cx="64" cy="39" r="2.200" fill={C.dark} /></>,
    <><Back c={C.dusk} /><path d="M0 56l36-24 28 18 34-28 62 38v32H0Z" fill={C.leaf2} /><path d="M0 74q80-10 160 0v18H0Z" fill={C.path} /><Someone x={78} y={86} h={60} top={C.blue} step={3} bag={C.me} hands={[[-9, -16], [10, -16]]} /><path d="M69.500 34q0-12 9-12t9 12l-3-3q-6-4-12 0Z" fill={C.blue} /><Rain lines={[[14, 8], [34, 22], [52, 6], [60, 40], [104, 14], [118, 36], [132, 8], [148, 26], [24, 52], [142, 52], [96, 48], [44, 66], [116, 62]]} /></>,
    <><Back c={C.blue} /><path d="M0 92Q40 40 160 30v62Z" fill={C.dusk} opacity=".45" />{([[30, 26, 7], [58, 42, 9], [84, 20, 6], [40, 62, 6], [130, 74, 6], [22, 78, 4]] as number[][]).map(([x, y, r]) => <g key={x}><circle cx={x} cy={y} r={r} fill={C.haze} /><circle cx={x - r * 0.300} cy={y - r * 0.300} r={r * 0.280} fill={C.paper} /></g>)}<circle cx="104" cy="50" r="28" fill={C.sky} /><circle cx="96" cy="46" r="11" fill={C.haze} /><circle cx="92" cy="42" r="3.200" fill={C.paper} /><circle cx="117" cy="58" r="7" fill={C.haze} /><circle cx="114.500" cy="56" r="2" fill={C.paper} /><circle cx="104" cy="50" r="28" stroke={C.dark} strokeWidth="5" fill="none" /><path d="M125 71l18 19" stroke={C.dark} strokeWidth="8" strokeLinecap="round" /></>,
    <><Back c={C.dark} /><rect x="0" y="0" width="79" height="92" fill={C.sky} /><path d="M0 62l24-24 18 14 16-18 21 26v32H0Z" fill={C.leaf} /><Someone x={38} y={86} h={56} top={C.blue} bag={C.wood2} hands={[[-9, -16], [12, -33]]} /><circle cx="64" cy="16" r="9" fill={C.leaf2} /><path d="M59.500 16l3.500 3.500 6-7" stroke={C.paper} strokeWidth="2.500" strokeLinecap="round" strokeLinejoin="round" fill="none" /><rect x="81" y="0" width="80" height="92" fill={C.wall} /><path d="M92 12h22v30H92Z" fill={C.sky} /><path d="M81 82h80v10H81Z" fill={C.wood} /><Someone x={122} y={86} h={56} top={C.plum} hair={C.wood2} hands={[[-8, -14], [8, -14]]} /><circle cx="146" cy="16" r="9" fill={C.red} /><path d="M142.500 12.500l7 7M149.500 12.500l-7 7" stroke={C.paper} strokeWidth="2.500" strokeLinecap="round" /></>,
  ),
  // The finished cup, one step after another, seeing it work, and the mistake to look out for.
  'product-demo': wide(
    <><Back c={C.leaf} /><path d="M0 70h160v22H0Z" fill={C.wood} /><ellipse cx="80" cy="76" rx="44" ry="6" fill={C.path} /><path d="M112 40h8a11 11 0 0 1 0 22h-12" stroke={C.paper} strokeWidth="6" fill="none" /><path d="M44 30h72l-8 40q-1 4-5 4H57q-4 0-5-4Z" fill={C.paper} /><ellipse cx="80" cy="30" rx="36" ry="9" fill={C.wall} /><ellipse cx="80" cy="30" rx="32" ry="7" fill={C.wood} /><path d="M80 35q-13-5-9-9t9 1q5-5 9-1t-9 9Z" fill={C.paper} /></>,
    <><Back c={C.dark} /><rect x="0" y="0" width="52" height="92" fill={C.sand} /><path d="M14 44h24v30H14Z" fill={C.wood} /><path d="M12 30h28l-4 14H16Z" fill={C.stone} /><path d="M26 30V18h16" stroke={C.dark} strokeWidth="3.500" fill="none" strokeLinecap="round" /><circle cx="44" cy="18" r="5" fill={C.skin} /><rect x="54" y="0" width="52" height="92" fill={C.haze} /><path d="M66 24h28l-10 26v4h-8v-4Z" fill={C.paper} /><path d="M69 32h22l-7 17h-8Z" fill={C.wood2} /><path d="M66 58h28v18q0 6-6 6H72q-6 0-6-6Z" fill={C.sky} /><path d="M66 68h28v8q0 6-6 6H72q-6 0-6-6Z" fill={C.wood2} /><path d="M80 24V8q-10-4-20-4" stroke={C.blue} strokeWidth="3" fill="none" /><rect x="108" y="0" width="53" height="92" fill={C.sky} /><Cup x={132} y={80} k={1.050} /><path d="M108 18l26 4-2 10-24 4Z" fill={C.stone} /><path d="M133 27q3 14 0 32" stroke={C.paper} strokeWidth="4" fill="none" strokeLinecap="round" /></>,
    <><Back c={C.leaf} /><circle cx="80" cy="50" r="38" fill={C.wall} /><circle cx="80" cy="50" r="31" fill={C.wood} /><path d="M80 73q-29-15-21-28t21 0q13-13 21 0t-21 28Z" fill={C.paper} /><path d="M118 50h14" stroke={C.wall} strokeWidth="9" strokeLinecap="round" /><path d="M164 4l-36 8 6 16 30 6Z" fill={C.stone} /><path d="M130 20Q112 26 101 38" stroke={C.paper} strokeWidth="4" fill="none" strokeLinecap="round" /></>,
    <><Back c={C.haze} /><path d="M0 70h160v22H0Z" fill={C.wood} /><path d="M94 38h8a11 11 0 0 1 0 22H90" stroke={C.paper} strokeWidth="6" fill="none" /><path d="M28 30h70l-8 40q-1 4-5 4H41q-4 0-5-4Z" fill={C.paper} /><path d="M24 30q4-12 18-10 10-8 22-2 14-4 20 4 16 0 16 8 2 6-6 8-2 14-6 16t-5-8q-2-8-10-6t-14-2-14 0-8 12-7 10-4-14q-4-4-2-14Z" fill={C.wood} /><path d="M20 78q16-6 34 0t36-2 12 4q-40 6-82-2Z" fill={C.wood2} /><circle cx="134" cy="28" r="12" fill={C.red} /><path d="M134 21v8" stroke={C.paper} strokeWidth="3.500" strokeLinecap="round" /><circle cx="134" cy="34.500" r="2" fill={C.paper} /></>,
  ),
}

/** The frames on a card, numbered in the order the story goes. */
export function StoryCover({ templateId }: { templateId: string }) {
  const story = STORIES[templateId]
  if (!story) return null
  return <span className={`story-cover ${story.height > story.width ? 'is-tall' : ''}`} aria-hidden="true">{story.frames.map((frame, n) => <span className="story-frame" key={n}><Frame story={story}>{frame}</Frame><i>{n + 1}</i></span>)}</span>
}

/** The frames with what each one stands for, larger, in a template's own window. */
export function StoryBoard({ templateId, beats, label }: { templateId: string; beats: string[]; label: string }) {
  const story = STORIES[templateId]
  return <ol className={`story-board ${story && story.height > story.width ? 'is-tall' : ''}`} aria-label={label}>{beats.map((beat, n) => <li key={beat}>
    {story?.frames[n] && <span className="story-frame" aria-hidden="true"><Frame story={story}>{story.frames[n]}</Frame></span>}<span className="story-beat"><b>{n + 1}</b>{beat}</span></li>)}</ol>
}

function Frame({ story, children }: { story: Story; children: ReactNode }) {
  return <svg viewBox={`0 0 ${story.width} ${story.height}`} preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" fill="none">{children}</svg>
}
