// All fixtures use integer cents. The last two orders illustrate both commission rules.
export const agent = '林澈';
const otherAgents = ['周牧', '许棠', '苏晴', '江屿'];
export function makeOrder(day, slot, profit, seller, mentor) {
  const platform = Math.round(profit * 30 / 100);
  const reward = mentor ? Math.round(profit * 21 / 100) : 0;
  return { id: 'FL-11' + String(day).padStart(2, '0') + '-' + String(slot).padStart(3, '0'),
    day, slot, profit, gmv: profit * 4, seller, mentor, platform, reward, direct: profit - platform - reward };
}
const historical = Array.from({length: 30}, (_, index) => {
  const day = index + 1;
  return Array.from({length: 4}, (_, i) => {
    const seller = i === 1 ? agent : otherAgents[(day+i)%4];
    const mentor = i === 2 ? agent : i === 1 ? '徐川' : null;
    const profit = 100 * (448 + ((day*373+i*79)%661) + day*19 + Math.round(Math.sin(day*0.65)*235));
    return makeOrder(day, i+1, profit, seller, mentor);
  });
}).flat();
export const orders = [...historical, makeOrder(30,5,10000,agent,null),makeOrder(30,6,10000,'许棠',agent)].reverse();
export const money = cents => (cents / 100).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
export const sum = (rows, key) => rows.reduce((n,o)=>n+o[key],0);
export const activity = orders.filter(o=>o.mentor===agent || o.seller===agent);
export const myShare = o => o.mentor === agent ? o.reward : o.direct;
export const earned = activity.reduce((total,o)=>total+myShare(o),0);
export const frozen = 125000;
export const withdrawn = 500000;
export const balance = earned - frozen - withdrawn;
export const orderTime = o => '11/' + String(o.day).padStart(2,'0') + ' · ' + ['','09:14','10:42','13:06','15:28','16:12','17:24'][o.slot];
