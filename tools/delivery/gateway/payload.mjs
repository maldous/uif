// The stock LiteLLM Responses bridge owns Chat translation and event parsing.
export function planRequest({model,input,tools=[],instructions,stream,store,previous_response_id}) {
  if (stream!==true || store===true || previous_response_id || !Array.isArray(input) ||
      typeof model!=='string' || !Array.isArray(tools) || tools.some(t=>t.type!=='function'))
    throw new TypeError('Unsupported subscription request');
  const history=input.map(item=>{
    if (item.role==='system') return {...item,role:'developer'};
    if (['user','assistant','developer'].includes(item.role) ||
        ['function_call','function_call_output','reasoning'].includes(item.type)) return item;
    throw new TypeError('Unsupported history item');
  });
  if (tools.length) history.unshift({type:'additional_tools',role:'developer',tools});
  return {model,input:history,instructions,stream:true,store:false};
}
