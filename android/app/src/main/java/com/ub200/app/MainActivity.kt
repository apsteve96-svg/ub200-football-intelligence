package com.ub200.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class MainActivity: ComponentActivity(){ override fun onCreate(savedInstanceState:Bundle?){ super.onCreate(savedInstanceState); setContent { UB200Screen() } } }
data class Fixture(val id:String,val home:String,val away:String,val competition:String,val kickoff:String,val status:String)
private suspend fun getApi(base:String,token:String,path:String):JSONObject=withContext(Dispatchers.IO){ val root=base.trim().trimEnd('/'); require(root.startsWith("https://")||root.startsWith("http://10.0.2.2")||root.startsWith("http://localhost")){"URL API invalide : HTTPS requis en production."}; val c=URL(root+path).openConnection() as HttpURLConnection; try{ c.requestMethod="GET"; c.connectTimeout=12000; c.readTimeout=15000; c.setRequestProperty("Accept","application/json"); if(token.isNotBlank()) c.setRequestProperty("Authorization","Bearer "+token); val code=c.responseCode; val stream=if(code in 200..299)c.inputStream else c.errorStream; val body=stream.bufferedReader().use{it.readText()}; if(code !in 200..299) error("API "+code+" : "+body); JSONObject(body) }finally{c.disconnect()} }
@OptIn(ExperimentalMaterial3Api::class)
@Composable fun UB200Screen(){ val ctx=LocalContext.current; val prefs=remember{ctx.getSharedPreferences("ub200",0)}; var base by remember{mutableStateOf(prefs.getString("base","http://10.0.2.2:8000")?: "")}; var token by remember{mutableStateOf("")}; var summary by remember{mutableStateOf("Connectez l'application à votre serveur UB200.")}; var fixtures by remember{mutableStateOf(listOf<Fixture>())}; var loading by remember{mutableStateOf(false)}; var error by remember{mutableStateOf("")}; var analysis by remember{mutableStateOf("")}; val scope= rememberCoroutineScope(); MaterialTheme { Scaffold(topBar={TopAppBar(title={Text("UB200 Football Intelligence")})}){ pad-> LazyColumn(Modifier.fillMaxSize().padding(pad).padding(16.dp),verticalArrangement=Arrangement.spacedBy(12.dp)){ item{ Text("Tableau de bord",style=MaterialTheme.typography.headlineSmall); OutlinedTextField(base,{base=it},label={Text("URL API UB200")},modifier=Modifier.fillMaxWidth(),singleLine=true); OutlinedTextField(token,{token=it},label={Text("Jeton API")},modifier=Modifier.fillMaxWidth(),singleLine=true,visualTransformation=PasswordVisualTransformation()); Button(enabled=!loading,onClick={prefs.edit().putString("base",base).apply(); scope.launch{loading=true;error="";try{val s=getApi(base,token,"/api/v1/summary");summary=s.optInt("matches").toString()+" matchs · "+s.optInt("finished")+" terminés · "+s.optInt("upcoming")+" à venir";val m=getApi(base,token,"/api/v1/matches?upcoming_only=true&limit=100").getJSONArray("items");fixtures=(0 until m.length()).map{m.getJSONObject(it).let{j->Fixture(j.getString("id"),j.getString("home_team"),j.getString("away_team"),j.getString("competition"),j.getString("kickoff"),j.getString("status"))}}}catch(e:Exception){error=e.message?:"Erreur API"}finally{loading=false}}}){Text(if(loading)"Chargement…" else "Connecter et actualiser")}; Text(summary); if(error.isNotBlank())Text(error,color=MaterialTheme.colorScheme.error); if(analysis.isNotBlank())Text(analysis) }; item{Text("Matchs disponibles",style=MaterialTheme.typography.titleLarge)}; items(fixtures,key={it.id}){f-> Card(Modifier.fillMaxWidth()){Column(Modifier.padding(12.dp)){Text(f.home+" — "+f.away,style=MaterialTheme.typography.titleMedium);Text(f.competition+" · "+f.kickoff+" · "+f.status,style=MaterialTheme.typography.bodySmall);TextButton(enabled=!loading,onClick={scope.launch{loading=true;try{val a=getApi(base,token,"/api/v1/matches/"+f.id+"/analysis");analysis=if(a.optBoolean("ready")){val p=a.getJSONObject("probabilities");val mr=a.optJSONObject("market_readiness");val one=if(mr?.optBoolean("1X2",false)==true)"VALIDÉ" else "NON VALIDÉ";val btts=if(mr?.optBoolean("BTTS",false)==true)"VALIDÉ" else "NON VALIDÉ";val total=if(mr?.optBoolean("total_goals",false)==true)"VALIDÉ" else "NON VALIDÉ";"1X2 ("+one+") : "+p.optDouble("home_win")+" / "+p.optDouble("draw")+" / "+p.optDouble("away_win")+" · BTTS ("+btts+") "+p.optDouble("btts")+" · Over 2.5 ("+total+") "+p.optDouble("over_25")}else "ABSTENTION : "+a.optJSONArray("reasons").toString()}catch(e:Exception){error=e.message?:"Analyse indisponible"}finally{loading=false}}}){Text("Analyser")}}}}; item{Text("Les probabilités sont des estimations, jamais des garanties. Les marchés non validés ne sont pas présentés comme fiables.",style=MaterialTheme.typography.bodySmall)} } } } }
