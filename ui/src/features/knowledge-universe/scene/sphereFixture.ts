import type { KnowledgeSceneViewModel } from '../adapter/types'

/** Authored visual-only MOCK. Coordinates and connections demonstrate composition,
 * not inference, force simulation, source extraction, confidence or persistence. */
const EN = ['Decision design', 'Attention', 'Learning', 'Context', 'Memory', 'Feedback', 'Patterns', 'Questions', 'Evidence', 'Perspective', 'Exploration', 'Practice', 'Reflection', 'Creativity', 'Motivation', 'Uncertainty', 'Language', 'Experience']
const ZH = ['決策設計', '注意力', '學習', '脈絡', '記憶', '回饋', '模式', '提問', '證據', '觀點', '探索', '練習', '反思', '創造力', '動機', '不確定性', '語言', '經驗']
const COMPACT = [[0,0,0],[-2.7,1.8,.7],[1.4,2.2,-1.6],[3,.3,1.1],[1.3,-2.2,2],[-1.6,-2.5,-1],[-3.2,-.8,1.7],[-1,3.3,2.1],[3,2,-.3],[.1,-.4,-3.2],[-2.4,1.1,-2.7],[2.4,-1.4,-2],[-.8,-1.4,3.3],[.2,3.6,-.3],[-3.6,-1.8,-.4],[3.6,-2,.3],[1.4,.8,3.4],[-1.2,-3.6,1.1]]
const LOOSE = [[-4,1,0],[-5,2.5,1.7],[-3,2.8,-1.3],[-5.7,-.2,.8],[-2.8,-.6,1.6],[-3.5,-1.8,-1], [3.1,1.4,-1],[4.8,2.8,.7],[2,3,-1.9],[5.7,.4,-.4],[3.6,-.2,1.8],[5.3,-1.4,-1.6],[-.2,-3.4,1.4],[1.2,-4.3,-.6],[-1.3,-4.8,.2],[.8,-2.7,3],[-1.7,-2.8,-1.7],[2,-4.1,1.9]]
const LINKS = [[0,1],[0,2],[0,3],[0,4],[0,5],[1,6],[1,7],[2,8],[2,9],[6,10],[3,11],[4,12],[7,13],[5,14],[11,15],[12,16],[14,17],[8,11],[9,10],[4,15],[6,12],[2,13],[0,9]]
export function sphereFixture(zh: boolean, loose = false, dense = false): KnowledgeSceneViewModel {
 const positions = loose ? LOOSE : COMPACT
 const count = dense ? 90 : EN.length
 const nodes = Array.from({length:count},(_,i)=>{
  const p=positions[i%positions.length], layer=Math.floor(i/positions.length)
  return {id:`mock.ui006.${i}`,knowledgeRef:`mock.ui006.${i}`,kind:'concept' as const,label:(zh?ZH:EN)[i%EN.length]+(layer?` · ${layer+1}`:''),description:zh?'MOCK 視覺節點與示範連線；不代表真實知識或已查證關係。':'MOCK visual node and illustrative connections; not real knowledge or verified relationships.',position:layer?[p[0]+(layer-2)*.24,p[1]+layer*.36,p[2]-layer*.62]:p,importance:i===0?.9:.5,domains:[],relationCount:0,claimCount:0,sourceCount:0,evidenceCount:0,prototype:true}
 })
 const edges=LINKS.map(([a,b],i)=>({id:`mock.ui006.edge.${i}`,knowledgeRef:`mock.ui006.edge.${i}`,sourceVisualId:`mock.ui006.${a}`,targetVisualId:`mock.ui006.${b}`,relationType:'MOCK_VISUAL_LINK',crossDomain:false,weak:true,strength:0,label:'MOCK'}))
 return {level:'galaxy',title:'MOCK',nodes,edges,camera:{position:[0,1,15],target:[0,0,0]},placementMethod:'MOCK_AUTHORED_VISUAL_LAYOUT'}
}
