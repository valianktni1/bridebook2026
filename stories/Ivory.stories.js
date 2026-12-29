// Local visual reviews only. Preview frames cannot submit, navigate or call a service.
const views = import.meta.glob('./generated/*.html',{query:'?raw',import:'default',eager:true});
export default {title:'Ivory Bridal/Workflows',parameters:{layout:'fullscreen'}};

function story(page,width='100%',dialog='',dark=false){
  return {render(){
    const frame=document.createElement('iframe');
    frame.setAttribute('sandbox','allow-scripts');
    frame.title='Fictional boutique · '+page;
    frame.style.cssText='display:block;border:0;height:100vh;margin:auto;max-width:100%;width:'+width;
    const html=views['./generated/'+page+'.html'];
    const scripts=['app','studio','trial-signup','atelier','boutique-preview','platform','quick-setup','access']
      .map(name=>'<script defer src="/static/'+name+'.js"></script>').join('');
    const boot=`<script>
      addEventListener('click', e=>{if(e.target.closest('a'))e.preventDefault()});
      addEventListener('submit', e=>e.preventDefault());
      window.fetch=async()=>new Response(JSON.stringify({days:[],times:[]}),{status:503});
      addEventListener('DOMContentLoaded',()=>{
        if(${dark})document.body.classList.add('evening');
        if('${dialog}'==='ib-help')document.getElementById('ib-install')?.click();
        else if('${dialog}')document.getElementById('${dialog}')?.showModal();
      });
    </script>`;
    // Render just the installation UI. Never register a real worker in a story.
    const install=html.includes('data-install') ? '<script defer src="/static/ivory-install.js" id="ivory-install" data-root="/shop/example" data-member="preview"></script>' : '';
    frame.srcdoc=html.replace('</head>',scripts+install+boot+'</head>');
    return frame;
  }};
}
export const TrialOnPhone=story('trial','390px');
export const SignupWelcome=story('signup-welcome','390px');
export const SignupWelcomeEvening=story('signup-welcome','100%','',true);
export const InstallOnPhone=story('install','390px');
export const InstallGuide=story('install','390px','ib-help');
export const InstallSettings=story('install-settings');
export const InstallGuideEvening=story('install','100%','ib-help',true);
export const Setup=story('setup');
export const SetupPhone=story('setup','390px');
export const HoursAndVisits=story('setup-hours');
export const BookingPagePreview=story('setup-share','390px');
export const FirstDay=story('empty','390px');
export const YourDay=story('day');
export const Evening=story('day','100%','',true);
export const Diary=story('week');
export const Brides=story('brides');
export const TeamAndRooms=story('day','100%','team-day');
export const Performance=story('day','100%','insights');
export const Booking=story('booking');
export const BridalPortal=story('portal');
export const ThreeDayReminder=story('trial-reminder','390px','iv-renew');
export const AdvancedGrant=story('advanced-grant','390px');
export const AdvancedAdmin=story('advanced-active');
export const AdvancedWelcome=story('advanced-start','390px');
export const AdvancedSetup=story('advanced-setup','390px');
export const AdvancedInventory=story('advanced-inventory');
export const AdvancedPayments=story('advanced-payments','390px');
export const MonthlyPlan=story('trial-review','390px');
export const RequestHelp=story('trial-help','390px');
export const PlatformOverview=story('admin-overview');
export const PlatformPhone=story('admin-overview','390px');
export const TrialDirectory=story('admin-trials');
export const ShopDirectory=story('admin-shops');
export const BoutiqueBin=story('admin-bin','390px');

export const ShopSignIn=story('access-login','390px');
export const RequestPassword=story('access-request','390px');
export const OlderLink=story('access-replaced','390px');
export const ChoosePassword=story('access-change','390px');
export const PasswordSaved=story('access-saved','390px');
export const SignInHelp=story('access-help');
export const BoutiqueAccount=story('boutique-account');
export const BoutiquePhone=story('boutique-account','360px');
export const ManualBoutique=story('boutique-manual','390px');
