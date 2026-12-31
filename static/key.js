const form=document.querySelector('#key')
const msg=document.querySelector('#msg')
const output=document.querySelector('#offline')
const issued=document.querySelector('#issued')
window.addEventListener('pagehide',()=>{
 output.textContent=''
 issued.hidden=true
 form.reset()
 form.hidden=false
})
async function send(action,credential){
 const body=new FormData(form)
 body.set('action',action)
 if(credential){
  body.delete('code')
  body.delete('setup')
  body.set('credential',JSON.stringify(credential))
 }
 const res=await fetch(location.pathname,{method:'POST',body})
 if(res.status===429)throw Error('Too many attempts. Wait a minute before trying again.')
 if(!res.ok || res.redirected)throw Error('Request declined. Check your code or passkey and start again.')
 return res.json()
}
form.onsubmit=async e=>{
 e.preventDefault()
 const button=form.querySelector('button')
 button.disabled=true
 msg.textContent='Waiting for your device…'
 try{
  const opts=await send('start')
  const P=PublicKeyCredential
  const key=opts.user?await navigator.credentials.create({publicKey:P.parseCreationOptionsFromJSON(opts)}):await navigator.credentials.get({publicKey:P.parseRequestOptionsFromJSON(opts)})
  const result=await send('finish',key.toJSON())
  if(result.recovery_code){
   output.textContent=result.recovery_code
   form.hidden=true
   issued.hidden=false
   document.querySelector('#continue').focus()
  }else location.assign(result.next)
 }catch(err){msg.textContent=err.message}
 finally{button.disabled=false;form.reset()}
}
