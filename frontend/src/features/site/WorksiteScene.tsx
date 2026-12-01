import { useEffect, useMemo } from 'react'
import type { ReactNode, RefObject } from 'react'
import { Canvas, useThree } from '@react-three/fiber'
import { Html, OrbitControls, Outlines } from '@react-three/drei'
import type { ThreeEvent } from '@react-three/fiber'
import type { SiteAsset, SiteAssetId, SunState } from './siteLayout'

export interface SiteColours {
  steel: string
  enclosure: string
  concrete: string
  sand: string
  dune: string
  duct: string
  watch: string
  alert: string
  selected: string
}

interface AssetProps {
  portal: RefObject<HTMLElement>
  asset: SiteAsset
  selected: boolean
  colours: SiteColours
  onSelect: (id: SiteAssetId) => void
  children: ReactNode
}

function toneColour(asset: SiteAsset, base: string, colours: SiteColours): string {
  if (asset.tone === 'health_alert') return colours.alert
  if (asset.tone === 'health_watch') return colours.watch
  return base
}

/** Groups an asset's meshes so a click anywhere on it selects it. */
function Asset({ portal, asset, selected, onSelect, children }: AssetProps) {
  return (
    <group
      name={asset.id}
      onClick={(event: ThreeEvent<MouseEvent>) => { event.stopPropagation(); onSelect(asset.id) }}
      onPointerOver={(event: ThreeEvent<PointerEvent>) => { event.stopPropagation(); document.body.style.cursor = 'pointer' }}
      onPointerOut={() => { document.body.style.cursor = '' }}
    >
      {children}
      <Html position={asset.labelAt} center zIndexRange={[20, 0]} portal={portal}>
        <button
          type="button"
          tabIndex={-1}
          className={`site-label tone-${asset.tone}${selected ? ' is-selected' : ''}`}
          onClick={() => onSelect(asset.id)}
        >
          <span>{asset.label}</span>
          {asset.values[0] && <strong>{asset.values[0].value}</strong>}
        </button>
      </Html>
    </group>
  )
}

function Box({ size, position, colour, selected, outline, cast = true, rotation }: {
  size: [number, number, number]
  position: [number, number, number]
  colour: string
  selected?: boolean
  outline?: string
  cast?: boolean
  rotation?: [number, number, number]
}) {
  return (
    <mesh position={position} rotation={rotation} castShadow={cast} receiveShadow>
      <boxGeometry args={size} />
      <meshStandardMaterial color={colour} roughness={0.75} metalness={0.15} />
      {selected && outline && <Outlines color={outline} thickness={0.12} toneMapped={false} />}
    </mesh>
  )
}

function Cylinder({ radius, height, position, colour, selected, outline, radiusTop, rotation }: {
  radius: number
  height: number
  position: [number, number, number]
  colour: string
  selected?: boolean
  outline?: string
  radiusTop?: number
  rotation?: [number, number, number]
}) {
  return (
    <mesh position={position} rotation={rotation} castShadow receiveShadow>
      <cylinderGeometry args={[radiusTop ?? radius, radius, height, 28]} />
      <meshStandardMaterial color={colour} roughness={0.6} metalness={0.3} />
      {selected && outline && <Outlines color={outline} thickness={0.12} toneMapped={false} />}
    </mesh>
  )
}

function Fence({ colour }: { colour: string }) {
  const posts = useMemo(() => {
    const items: [number, number][] = []
    for (let x = -36; x <= 36; x += 6) items.push([x, -26], [x, 26])
    for (let z = -20; z <= 20; z += 6) items.push([-36, z], [36, z])
    return items
  }, [])
  return (
    <group>
      {posts.map(([x, z]) => (
        <mesh key={`${x},${z}`} position={[x, 1.1, z]}>
          <cylinderGeometry args={[0.06, 0.06, 2.2, 6]} />
          <meshStandardMaterial color={colour} />
        </mesh>
      ))}
      {[[0, -26, 72, 0], [0, 26, 72, 0], [-36, 0, 52, Math.PI / 2], [36, 0, 52, Math.PI / 2]].map(([x, z, length, rot]) => (
        <mesh key={`${x},${z}`} position={[x, 1.1, z]} rotation={[0, rot, 0]}>
          <planeGeometry args={[length, 2]} />
          <meshStandardMaterial color={colour} transparent opacity={0.18} side={2} />
        </mesh>
      ))}
    </group>
  )
}

function Dunes({ colour }: { colour: string }) {
  const dunes: [number, number, number, number][] = [
    [-90, -70, 34, 5], [-20, -95, 42, 6], [70, -80, 38, 4.5], [110, 10, 30, 4], [-110, 30, 36, 5], [40, 95, 44, 6], [-60, 90, 30, 4],
  ]
  return (
    <group>
      {dunes.map(([x, z, r, h]) => (
        <mesh key={`${x},${z}`} position={[x, -h * 0.7, z]} scale={[r, h * 1.7, r * 0.6]} receiveShadow>
          <sphereGeometry args={[1, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2]} />
          <meshStandardMaterial color={colour} roughness={1} />
        </mesh>
      ))}
    </group>
  )
}

/** Widen the view on tall (phone) viewports so the whole site stays in frame. */
function FitCamera() {
  const get = useThree((state) => state.get)
  const aspect = useThree((state) => state.size.width / Math.max(1, state.size.height))
  useEffect(() => {
    const { camera, invalidate } = get()
    if (!('fov' in camera)) return
    camera.fov = aspect < 1 ? 58 : aspect < 1.4 ? 44 : 36
    camera.updateProjectionMatrix()
    invalidate()
  }, [aspect, get])
  return null
}

/** Demand rendering: draw a frame whenever the scene's props change. */
function SceneInvalidate() {
  const invalidate = useThree((state) => state.invalidate)
  useEffect(() => { invalidate() })
  return null
}

export function WorksiteScene({ portal, assets, selectedId, onSelect, sun, running, colours, reduceMotion }: {
  portal: RefObject<HTMLElement>
  assets: SiteAsset[]
  selectedId: SiteAssetId | null
  onSelect: (id: SiteAssetId) => void
  sun: SunState
  running: boolean
  colours: SiteColours
  reduceMotion: boolean
}) {
  const byId = Object.fromEntries(assets.map((asset) => [asset.id, asset])) as Record<SiteAssetId, SiteAsset>
  const is = (id: SiteAssetId) => selectedId === id
  const out = colours.selected
  const night = sun.daylight < 0.25

  return (
    <Canvas
      frameloop="demand"
      shadows
      dpr={[1, 2]}
      camera={{ position: [-58, 40, 66], fov: 36, near: 0.5, far: 600 }}
      gl={{ antialias: true }}
      onPointerMissed={() => { document.body.style.cursor = '' }}
    >
      <SceneInvalidate />
      <FitCamera />
      <color attach="background" args={[sun.sky]} />
      <fog attach="fog" args={[sun.sky, 120, 320]} />
      <hemisphereLight args={['#e6eef5', colours.sand, 0.3 + 1.1 * sun.daylight]} />
      <directionalLight
        position={sun.position}
        intensity={0.15 + 2.4 * sun.daylight}
        color={sun.daylight > 0.4 ? '#fff4e0' : '#ffb27a'}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-50}
        shadow-camera-right={50}
        shadow-camera-top={50}
        shadow-camera-bottom={-50}
        shadow-camera-far={300}
      />
      {night && [[-20, 10, 14], [16, 10, -14], [30, 10, 14]].map(([x, y, z]) => (
        <pointLight key={`${x},${z}`} position={[x, y, z]} intensity={260} distance={40} color="#ffd9a0" />
      ))}

      {/* Ground: desert, concrete pad, fence */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <circleGeometry args={[300, 64]} />
        <meshStandardMaterial color={colours.sand} roughness={1} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[2, 0.02, 0]} receiveShadow>
        <planeGeometry args={[64, 44]} />
        <meshStandardMaterial color={colours.concrete} roughness={0.95} />
      </mesh>
      <Dunes colour={colours.dune} />
      <Fence colour={colours.steel} />

      {/* Generator, cold end */}
      <Asset asset={byId.generator} selected={is('generator')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[11, 5, 5]} position={[-10.5, 2.5, 0]} colour={colours.enclosure} selected={is('generator')} outline={out} />
        <Box size={[2, 3, 3.6]} position={[-4, 1.5, 0]} colour={colours.steel} selected={is('generator')} outline={out} />
      </Asset>

      {/* Gas turbine package */}
      <Asset asset={byId.gas_turbine} selected={is('gas_turbine')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[19, 6, 6]} position={[7.5, 3, 0]} colour={toneColour(byId.gas_turbine, colours.enclosure, colours)} selected={is('gas_turbine')} outline={out} />
        <Box size={[19.4, 0.4, 6.4]} position={[7.5, 6.2, 0]} colour={colours.steel} selected={is('gas_turbine')} outline={out} />
        {[2, 7, 12].map((x) => <Box key={x} size={[1.4, 1.2, 1.4]} position={[x, 7, 2]} colour={colours.steel} />)}
      </Asset>

      {/* Inlet filter house above the compressor end, ducted down to the plenum */}
      <Asset asset={byId.filter_house} selected={is('filter_house')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[8, 6, 8]} position={[0.5, 12, -1]} colour={toneColour(byId.filter_house, colours.duct, colours)} selected={is('filter_house')} outline={out} />
        {[-2.4, 0, 2.4].map((y) => (
          <Box key={y} size={[8.4, 0.25, 1.4]} position={[0.5, 12 + y, -5.4]} rotation={[0.6, 0, 0]} colour={colours.steel} cast={false} />
        ))}
        <Box size={[3.4, 3.2, 3.4]} position={[0.5, 7.6, -1]} colour={colours.duct} selected={is('filter_house')} outline={out} />
        {[[-3, -4.5], [4, -4.5], [-3, 2.5], [4, 2.5]].map(([x, z]) => (
          <Box key={`${x},${z}`} size={[0.35, 9, 0.35]} position={[x, 4.5, z]} colour={colours.steel} />
        ))}
      </Asset>

      {/* Exhaust diffuser and stack, hot end */}
      <Asset asset={byId.exhaust_stack} selected={is('exhaust_stack')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[6, 5, 5.4]} position={[19.5, 2.5, 0]} colour={colours.duct} selected={is('exhaust_stack')} outline={out} />
        <Cylinder radius={2.6} radiusTop={2.3} height={24} position={[22.5, 12, 0]} colour={toneColour(byId.exhaust_stack, colours.steel, colours)} selected={is('exhaust_stack')} outline={out} />
        {running && !reduceMotion && (
          <mesh position={[22.5, 27.5, 0]}>
            <coneGeometry args={[3.6, 7, 24, 1, true]} />
            <meshStandardMaterial color="#e9e3d8" transparent opacity={0.16} depthWrite={false} />
          </mesh>
        )}
      </Asset>

      {/* Step-up transformer */}
      <Asset asset={byId.transformer} selected={is('transformer')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[4.5, 3.8, 3.6]} position={[-17, 1.9, 11]} colour={colours.enclosure} selected={is('transformer')} outline={out} />
        {[-1.4, 0, 1.4].map((x) => <Cylinder key={x} radius={0.22} height={1.6} position={[-17 + x, 4.6, 11]} colour="#b9c2c9" />)}
        {[-1.6, -0.8, 0, 0.8, 1.6].map((x) => <Box key={x} size={[0.15, 3, 1]} position={[-17 + x, 1.9, 13.3]} colour={colours.steel} />)}
      </Asset>

      {/* Fuel gas skid, piped to the combustor section */}
      <Asset asset={byId.fuel_gas_skid} selected={is('fuel_gas_skid')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[7, 0.4, 3.2]} position={[5, 0.2, 12]} colour={colours.steel} selected={is('fuel_gas_skid')} outline={out} />
        <Cylinder radius={0.8} height={4.6} position={[3, 2.7, 12]} colour="#c9a227" selected={is('fuel_gas_skid')} outline={out} />
        <Box size={[2.4, 1.8, 2]} position={[6.6, 1.3, 12]} colour={colours.enclosure} />
        <Cylinder radius={0.18} height={9} position={[7, 1.2, 7.5]} rotation={[Math.PI / 2, 0, 0]} colour="#c9a227" />
      </Asset>

      {/* Control room and twin services */}
      <Asset asset={byId.control_room} selected={is('control_room')} colours={colours} onSelect={onSelect} portal={portal}>
        <Box size={[12, 3.8, 4.5]} position={[-15, 1.9, -15]} colour={toneColour(byId.control_room, '#dfe2e5', colours)} selected={is('control_room')} outline={out} />
        <Box size={[12.4, 0.3, 4.9]} position={[-15, 3.95, -15]} colour={colours.steel} />
        <mesh position={[-10, 4.6, -15]}>
          <sphereGeometry args={[0.35, 16, 12]} />
          <meshStandardMaterial color={byId.control_room.tone === 'health_alert' ? colours.alert : '#3fbf7f'} emissive={byId.control_room.tone === 'health_alert' ? colours.alert : '#3fbf7f'} emissiveIntensity={1.4} />
        </mesh>
      </Asset>

      {/* Weather mast */}
      <Asset asset={byId.met_mast} selected={is('met_mast')} colours={colours} onSelect={onSelect} portal={portal}>
        <Cylinder radius={0.12} height={11} position={[27, 5.5, -13]} colour={colours.steel} selected={is('met_mast')} outline={out} />
        <Box size={[2, 0.12, 0.12]} position={[27, 10.6, -13]} colour={colours.steel} />
        <Cylinder radius={0.25} height={0.5} position={[27.9, 10.95, -13]} colour="#e6e6e6" />
      </Asset>

      <OrbitControls
        makeDefault
        target={[4, 7, 0]}
        enableDamping={!reduceMotion}
        dampingFactor={0.08}
        minDistance={18}
        maxDistance={150}
        maxPolarAngle={Math.PI / 2 - 0.06}
      />
    </Canvas>
  )
}
