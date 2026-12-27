import type { GamePiece } from '../models/game';

/** Country-specific piece art, shared by Position Studio and the Learn screen. */
export const pieceAsset=(piece:Pick<GamePiece,'color'|'type'|'position'>,whiteCountry:string,blackCountry:string)=>{
  const country=piece.color==='white'?whiteCountry:blackCountry;
  const special:Record<string,string|undefined>={
    USA:piece.type==='rook'?'tank-rook':undefined,FRANCE:piece.type==='king'?'napoleon-king':undefined,
    RUSSIA:piece.type==='queen'?'russia-king':undefined,VATICAN_CITY:piece.type==='king'?'pope-king':undefined,
    UK:piece.type==='king'?'uk-king':undefined,GERMANY:piece.type==='knight'?'explosive-knight':undefined,
    SAUDI_ARABIA:piece.type==='bishop'?'desert-bishop':undefined,JAPAN:piece.type==='bishop'?'sakura-bishop':undefined,
    JEFF:piece.type==='queen'?'nuclear-queen':undefined,AUSTRALIA:piece.type==='bishop'?'poison-bishop':undefined,
    INDIA:piece.type==='knight'?'shield-knight':undefined,NDONGO:piece.type==='queen'?'ndongo-queen':undefined,
    MEXICO:piece.type==='pawn'&&piece.position.endsWith(piece.color==='white'?'4':'5')?'wall-pawn':undefined,
  };
  return `/assets/pieces/generated/${piece.color}-${special[country]??piece.type}.png`;
};
export const pieceBadge=(piece:GamePiece,whiteCountry:string,blackCountry:string)=>{
  const country=piece.color==='white'?whiteCountry:blackCountry;
  const badge:Record<string,string|undefined>={USA:piece.type==='rook'?'fortified':undefined,GERMANY:piece.type==='knight'?'blast':undefined,JEFF:piece.type==='queen'?'blast':undefined,AUSTRALIA:piece.type==='bishop'?'poison':undefined,INDIA:piece.type==='knight'?'fortified':undefined,COLOMBIA:piece.type==='queen'?'cartel':undefined,NDONGO:piece.type==='queen'?'royal':undefined};
  return badge[country]?`/assets/power-badges/${badge[country]}.png`:null;
};
