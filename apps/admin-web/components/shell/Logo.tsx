import Image from 'next/image';

// The approved, locked Vocabist logo (frontend/assets/brand/vocabist-logo.png, copied byte for byte;
// 1225 x 349). Never redrawn or recoloured: on dark surfaces it sits on an ivory plaque.
const W = 1225;
const H = 349;

export function Logo({ width = 150, plaque = false }: { width?: number; plaque?: boolean }) {
  const img = <Image src="/brand/vocabist-logo.png" alt="Vocabist" width={W} height={H} priority
    style={{ width, height: Math.round((width * H) / W) }} />;
  return plaque ? <span className="inline-flex rounded-xl bg-[#F8F4EA] px-3 py-2">{img}</span> : img;
}
